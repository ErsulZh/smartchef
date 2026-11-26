import json
from unittest.mock import Mock, patch

from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from .recipe_format import RECIPE_PREFIX, RecipeFormatError, parse_recipe_json, recipe_to_display_text, recipe_to_text
from .models import SavedRecipe
from .views import create_openrouter_completion, is_retryable_ai_error
from .editor import PENDING, UNDO


class RecipeFormatTests(SimpleTestCase):
    def test_valid_recipe_is_accepted(self):
        recipe = parse_recipe_json(json.dumps({"title": "Омлет", "ingredients": ["Яйца"], "steps": ["Взбейте яйца."]}))
        self.assertEqual(recipe["title"], "Омлет")
        self.assertTrue(recipe_to_text(recipe).startswith(f"{RECIPE_PREFIX}\n"))
        self.assertIn("Ингредиенты", recipe_to_display_text(recipe))

    def test_extra_key_is_rejected(self):
        with self.assertRaises(RecipeFormatError):
            parse_recipe_json('{"title":"x","ingredients":["a"],"steps":["b"],"extra":true}')

    def test_duplicate_key_is_rejected(self):
        with self.assertRaises(RecipeFormatError):
            parse_recipe_json('{"title":"x","title":"y","ingredients":["a"],"steps":["b"]}')

    def test_prefixed_recipe_and_1200_character_step_are_accepted(self):
        raw = RECIPE_PREFIX + "\n" + json.dumps({"title": "x", "ingredients": ["a"], "steps": ["x" * 1200]})
        self.assertEqual(len(parse_recipe_json(raw)["steps"][0]), 1200)

    def test_response_larger_than_30000_characters_is_rejected(self):
        with self.assertRaises(RecipeFormatError):
            parse_recipe_json("x" * 30001)


class RecipeFlowTests(TestCase):
    recipe = {"title": "Omelet", "ingredients": ["egg"], "steps": ["mix", "cook"]}

    def set_draft(self, structured=True):
        session = self.client.session
        session["smartchef_draft"] = {
            "token": "00000000-0000-0000-0000-000000000001", "products": "egg",
            "recipe": recipe_to_text(self.recipe) if structured else "Old recipe text",
            "language": "ru", "minutes": 15, "vegetarian": False,
        }
        if structured:
            session["smartchef_cooking_draft"] = self.recipe
        session.save()

    def test_t1_new_recipe_can_save_and_reopen(self):
        self.set_draft()
        self.assertContains(self.client.get(reverse("recipes:cooking")), "Omelet")
        response = self.client.post(reverse("recipes:save_recipe"))
        self.assertRedirects(response, "/saved/?language=ru")
        saved = SavedRecipe.objects.get()
        self.assertContains(self.client.get(reverse("recipes:saved_recipe_detail", args=[saved.token])), "Omelet")

    def test_t3_legacy_recipe_and_session_remain_readable_without_steps(self):
        self.set_draft(structured=False)
        response = self.client.get(reverse("recipes:cooking"))
        self.assertContains(response, "Old recipe text")
        self.assertNotContains(response, "cooking-recipe-data")

    def test_t6_exit_keeps_unsaved_draft_available(self):
        self.set_draft()
        response = self.client.get(reverse("recipes:index") + "?language=ru&draft=1")
        self.assertContains(response, "Omelet")
        self.assertContains(response, "Сохранить рецепт")

    def test_t7_recipe_data_is_escaped_from_script_injection(self):
        unsafe = {"title": "x", "ingredients": ["a"], "steps": ["</script><script>alert(1)</script>"]}
        session = self.client.session
        session["smartchef_cooking_draft"] = unsafe
        session.save()
        response = self.client.get(reverse("recipes:cooking"))
        self.assertNotContains(response, "</script><script>alert(1)</script>")

    @patch("recipes.views.time.sleep")
    @patch("recipes.views.requests.post")
    def test_t2_transient_ai_error_is_retried(self, post, sleep):
        response = Mock()
        response.json.return_value = {"choices": [{"message": {"content": "recipe"}}]}
        post.side_effect = [RuntimeError("503 service_unavailable"), response]
        self.assertEqual(create_openrouter_completion("key", "model", "prompt"), "recipe")
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_t2_daily_quota_error_is_not_retried(self):
        self.assertFalse(is_retryable_ai_error(RuntimeError("Rate limit exceeded: 20 requests per day")))


class EditorProposalTests(TestCase):
    def setUp(self):
        self.original = recipe_to_text({"title": "Omelet", "ingredients": ["egg"], "steps": ["Bake it"]})
        self.saved = SavedRecipe.objects.create(products="egg", recipe=self.original, language="ru")
        self.url = reverse("recipes:edit_recipe", args=[self.saved.token]) + "?language=ru"

    def test_editor_shows_request_form_without_changing_recipe(self):
        response = self.client.get(self.url)
        self.assertContains(response, "Запрос изменения")
        self.assertContains(response, "Получить предложение")
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)

    def test_editor_rejects_short_request_and_never_writes_recipe(self):
        response = self.client.post(self.url, {"instruction": "ab"})
        self.assertEqual(response.status_code, 400)
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)

    @patch("recipes.editor.propose_edit")
    def test_valid_proposal_is_pending_and_never_writes_recipe(self, propose):
        propose.return_value = json.dumps({"title": "Pan omelet", "ingredients": ["egg"], "steps": ["Cook in a pan"]})
        response = self.client.post(self.url, {"instruction": "Adapt the oven method for a pan"}, follow=True)
        self.assertContains(response, "Предложение ещё не сохранено")
        self.assertContains(response, "Pan omelet")
        self.assertIn(PENDING, self.client.session)
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)

    def create_pending(self):
        candidate = json.dumps({"title": "Pan omelet", "ingredients": ["egg"], "steps": ["Cook in a pan"]})
        with patch("recipes.editor.propose_edit", return_value=candidate):
            self.client.post(self.url, {"instruction": "Adapt the oven method for a pan"})
        return self.client.session[PENDING]["token"]

    def test_accept_uses_server_pending_and_ignores_forged_recipe(self):
        token = self.create_pending()
        response = self.client.post(self.url, {"action": "accept", "token": token, "recipe": "FORGED"})
        self.assertEqual(response.status_code, 302)
        self.saved.refresh_from_db()
        self.assertNotEqual(self.saved.recipe, self.original)
        self.assertIn("Pan omelet", self.saved.recipe)
        self.assertNotIn(PENDING, self.client.session)
        self.assertIn(UNDO, self.client.session)

    def test_reject_removes_pending_and_keeps_original(self):
        token = self.create_pending()
        response = self.client.post(self.url, {"action": "reject", "token": token})
        self.assertEqual(response.status_code, 302)
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)
        self.assertNotIn(PENDING, self.client.session)

    def test_double_or_stale_accept_cannot_overwrite_recipe(self):
        token = self.create_pending()
        self.client.post(self.url, {"action": "accept", "token": token})
        accepted = SavedRecipe.objects.get(pk=self.saved.pk).recipe
        self.assertEqual(self.client.post(self.url, {"action": "accept", "token": token}).status_code, 409)
        SavedRecipe.objects.filter(pk=self.saved.pk).update(recipe=self.original)
        stale_token = self.create_pending()
        SavedRecipe.objects.filter(pk=self.saved.pk).update(recipe="external update")
        self.assertEqual(self.client.post(self.url, {"action": "accept", "token": stale_token}).status_code, 409)
        self.assertEqual(SavedRecipe.objects.get(pk=self.saved.pk).recipe, "external update")
        self.assertIn("Pan omelet", accepted)

    @patch("recipes.editor.propose_edit", return_value='{"title":"x","ingredients":[],"steps":[]}')
    def test_invalid_candidate_does_not_create_pending_or_write_recipe(self, propose):
        response = self.client.post(self.url, {"instruction": "Adapt the oven method for a pan"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(PENDING, self.client.session)
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)

    @patch("recipes.editor.propose_edit", side_effect=TimeoutError("provider timeout"))
    def test_provider_error_keeps_recipe_and_creates_no_pending(self, propose):
        response = self.client.post(self.url, {"instruction": "Adapt the oven method for a pan"})
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(PENDING, self.client.session)
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)

    def accept_pending(self):
        pending_token = self.create_pending()
        response = self.client.post(self.url, {"action": "accept", "token": pending_token})
        self.assertEqual(response.status_code, 302)
        return self.client.session[UNDO]["token"]

    def test_undo_restores_exact_snapshot_once(self):
        undo_token = self.accept_pending()
        accepted = SavedRecipe.objects.get(pk=self.saved.pk).recipe
        response = self.client.post(self.url, {"action": "undo", "token": undo_token})
        self.assertEqual(response.status_code, 302)
        self.saved.refresh_from_db()
        self.assertEqual(self.saved.recipe, self.original)
        self.assertNotEqual(accepted, self.original)
        self.assertNotIn(UNDO, self.client.session)
        self.assertEqual(self.client.post(self.url, {"action": "undo", "token": undo_token}).status_code, 409)

    def test_stale_undo_never_overwrites_newer_recipe(self):
        undo_token = self.accept_pending()
        SavedRecipe.objects.filter(pk=self.saved.pk).update(recipe="external update")
        response = self.client.post(self.url, {"action": "undo", "token": undo_token})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(SavedRecipe.objects.get(pk=self.saved.pk).recipe, "external update")
