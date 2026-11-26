import uuid
import logging
import time
from pathlib import Path

import requests

from django.conf import settings
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST
from dotenv import dotenv_values

from .catalog import CATEGORIES, PRODUCTS, build_products
from .models import SavedRecipe
from .recipe_format import RecipeFormatError, parse_recipe_json, recipe_to_display_text, recipe_to_text


logger = logging.getLogger(__name__)
# Keep the interactive page responsive even when the provider is overloaded.
AI_TIMEOUT_SECONDS = 20
AI_RETRY_ATTEMPTS = 2
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def log_ai_failure(error, api_key=""):
    """Store a short, redacted local diagnostic for the development server."""
    message = str(error).replace(api_key, "<redacted>").replace("\n", " ")[:500]
    line = f"{type(error).__name__}: {message}\n"
    logger.error("AI request failed: %s", line.strip())
    try:
        with (Path(settings.BASE_DIR) / "smartchef_debug.log").open("a", encoding="utf-8") as log_file:
            log_file.write(line)
    except OSError:
        pass


def is_retryable_ai_error(error):
    message = str(error).lower()
    if is_ai_quota_error(error):
        return False
    return any(marker in message for marker in ("timed out", "timeout", "429", "500", "502", "503", "504", "service_unavailable", "high demand"))


def is_ai_quota_error(error):
    message = str(error).lower()
    return "rate limit exceeded" in message or "requests per day" in message or "resource_exhausted" in message


def create_openrouter_completion(api_key, model, prompt):
    """Request a recipe from OpenRouter with a bounded retry for temporary failures."""
    for attempt in range(AI_RETRY_ATTEMPTS):
        try:
            response = requests.post(
                OPENROUTER_URL,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0.2},
                timeout=AI_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("OpenRouter returned no text content.")
            return content
        except Exception as exc:
            if not is_retryable_ai_error(exc) or attempt == AI_RETRY_ATTEMPTS - 1:
                raise
            time.sleep(2 ** attempt)


TEXT = {
    "kk": {
        "invalid_minutes": "Дайындау уақытын дұрыс таңдаңыз.",
        "missing_key": ".env файлын OPENROUTER_API_KEY мәнімен толтырыңыз.",
        "api_error": "AI сервисінен рецепт алу мүмкін болмады. Кейінірек қайталап көріңіз.",
        "api_timeout": "AI сервисі 20 секунд ішінде жауап бермеді. Интернетті немесе кейінірек қайталап көріңіз.",
        "api_busy": "AI сервисі уақытша бос емес. Бірнеше секундтан кейін қайталап көріңіз.",
        "api_quota": "AI сервисінің лимиті таусылды. Лимит жаңарғаннан кейін қайталап көріңіз.",
        "empty_recipe": "AI сервисі рецепт қайтармады. Кейінірек қайталап көріңіз.",
        "invalid_format": "AI сервисі рецепт пішімін дұрыс қайтармады. Кейінірек қайталап көріңіз.",
        "vegetarian_yes": "иә",
        "vegetarian_no": "жоқ",
    },
    "ru": {
        "invalid_minutes": "Выберите корректное время приготовления.",
        "missing_key": "Заполните OPENROUTER_API_KEY в файле .env.",
        "api_error": "Не удалось получить рецепт от AI-сервиса. Попробуйте позже.",
        "api_timeout": "AI-сервис не ответил за 20 секунд. Проверьте интернет или попробуйте позже.",
        "api_busy": "AI-сервис временно перегружен. Повторите попытку через несколько секунд.",
        "api_quota": "Исчерпан лимит AI-сервиса. Повторите после обновления лимита.",
        "empty_recipe": "AI-сервис не вернул рецепт. Попробуйте позже.",
        "invalid_format": "AI-сервис вернул рецепт в неверном формате. Попробуйте позже.",
        "vegetarian_yes": "да",
        "vegetarian_no": "нет",
    },
}


def index(request):
    language = request.GET.get("language", "kk")
    language = language if language in TEXT else "kk"
    products = ""
    minutes = "30"
    vegetarian = False
    recipe = ""
    error = ""
    can_save = False
    selected_products = []

    if request.method == "GET" and request.GET.get("draft") == "1":
        draft = request.session.get("smartchef_draft")
        cooking_draft = request.session.get("smartchef_cooking_draft")
        if draft and cooking_draft:
            products = draft["products"]
            minutes = str(draft["minutes"])
            vegetarian = draft["vegetarian"]
            recipe = recipe_to_display_text(cooking_draft)
            can_save = True

    if request.method == "POST":
        language = request.POST.get("language", "kk")
        language = language if language in TEXT else "kk"
        products = request.POST.get("products", "")
        minutes = request.POST.get("minutes", "30")
        vegetarian = request.POST.get("vegetarian") == "1"
        raw_ids = request.POST.getlist("selected_products")
        selected_products = list(dict.fromkeys(raw_ids))
        action = request.POST.get("action", "")

        if action == "language":
            request.session.pop("smartchef_draft", None)
            request.session.pop("smartchef_cooking_draft", None)
            try:
                selected_products, _ = build_products(selected_products, products, language)
            except ValueError:
                selected_products = [item for item in selected_products if item in {p["id"] for p in PRODUCTS}]
        elif action == "generate":
            request.session.pop("smartchef_draft", None)
            request.session.pop("smartchef_cooking_draft", None)
            if minutes not in {"15", "30", "60"}:
                error = TEXT[language]["invalid_minutes"]
            else:
                try:
                    selected_products, combined = build_products(selected_products, products, language)
                except ValueError as exc:
                    error = str(exc)
                else:
                    config = dotenv_values(settings.BASE_DIR / ".env")
                    api_key = (config.get("OPENROUTER_API_KEY") or "").strip()
                    model = (config.get("OPENROUTER_MODEL") or "").strip() or "openrouter/free"
                    if not api_key or api_key == "PASTE_YOUR_KEY_HERE":
                        error = TEXT[language]["missing_key"]
                    else:
                        language_name = "қазақ тілі" if language == "kk" else "русский язык"
                        vegetarian_text = TEXT[language]["vegetarian_yes"] if vegetarian else TEXT[language]["vegetarian_no"]
                        prompt = (
                            f"Жауапты тек {language_name} тілінде бер. Бір ғана рецепт жаса.\n"
                            f"Өнімдер: {combined}\nДайындау уақыты: {minutes} минут\n"
                            f"Вегетариандық шектеу: {vegetarian_text}\n\n"
                            "Return only JSON with exactly title, ingredients and steps. "
                            "Title: 1-120 characters; "
                            "ingredients: 1-24 nonempty strings; steps: 1-12 nonempty strings. No markdown."
                        )
                        try:
                            raw_recipe = create_openrouter_completion(api_key, model, prompt).strip()
                            if not raw_recipe:
                                error = TEXT[language]["empty_recipe"]
                            else:
                                structured_recipe = parse_recipe_json(raw_recipe)
                                recipe = recipe_to_text(structured_recipe)
                                request.session["smartchef_draft"] = {
                                    "token": str(uuid.uuid4()), "products": combined, "recipe": recipe,
                                    "language": language, "minutes": int(minutes), "vegetarian": vegetarian,
                                }
                                request.session["smartchef_cooking_draft"] = structured_recipe
                                return redirect(f"{reverse('recipes:cooking')}?language={language}")
                        except RecipeFormatError as exc:
                            logger.info("AI response format rejected: %s", exc)
                            log_ai_failure(exc)
                            error = TEXT[language]["invalid_format"]
                        except Exception as exc:
                            log_ai_failure(exc, api_key)
                            error_text = str(exc).lower()
                            if is_ai_quota_error(exc):
                                error = TEXT[language]["api_quota"]
                            elif "timed out" in error_text or "timeout" in error_text:
                                error = TEXT[language]["api_timeout"]
                            elif is_retryable_ai_error(exc):
                                error = TEXT[language]["api_busy"]
                            else:
                                error = TEXT[language]["api_error"]

    return render(request, "recipes/index.html", {
        "language": language, "products": products, "minutes": minutes,
        "vegetarian": vegetarian, "recipe": recipe, "error": error, "can_save": can_save,
        "categories": CATEGORIES, "catalog_products": PRODUCTS, "selected_products": selected_products,
        "catalog_data": {"categories": CATEGORIES, "products": PRODUCTS, "language": language},
    })


@require_POST
def save_recipe(request):
    draft = request.session.get("smartchef_draft")
    if not draft:
        return redirect("recipes:index")
    SavedRecipe.objects.get_or_create(token=draft["token"], defaults={
        "products": draft["products"], "recipe": draft["recipe"], "language": draft["language"],
        "minutes": draft["minutes"], "vegetarian": draft["vegetarian"],
    })
    language = draft["language"] if draft["language"] in TEXT else "kk"
    return redirect(f"{reverse('recipes:saved_recipes')}?language={language}")


def saved_recipes(request):
    language = request.GET.get("language", "kk")
    language = language if language in TEXT else "kk"
    saved_recipes = []
    for saved_recipe in SavedRecipe.objects.all():
        try:
            saved_recipe.display_recipe = recipe_to_display_text(parse_recipe_json(saved_recipe.recipe))
        except RecipeFormatError:
            # Recipes written before cooking mode remain readable as-is.
            saved_recipe.display_recipe = saved_recipe.recipe
        saved_recipes.append(saved_recipe)
    return render(request, "recipes/saved.html", {"saved_recipes": saved_recipes, "language": language})


def saved_recipe_detail(request, token):
    language = request.GET.get("language", "kk")
    language = language if language in TEXT else "kk"
    saved_recipe = get_object_or_404(SavedRecipe, token=token)
    try:
        recipe = parse_recipe_json(saved_recipe.recipe)
    except RecipeFormatError:
        recipe = None
    return render(request, "recipes/saved_detail.html", {
        "language": language, "saved_recipe": saved_recipe, "recipe": recipe,
    })


def cooking(request):
    language = request.GET.get("language", "kk")
    language = language if language in TEXT else "kk"
    recipe = request.session.get("smartchef_cooking_draft")
    if recipe:
        return render(request, "recipes/cooking.html", {"language": language, "recipe": recipe})
    legacy_draft = request.session.get("smartchef_draft")
    if legacy_draft and legacy_draft.get("recipe"):
        return render(request, "recipes/cooking.html", {
            "language": language, "legacy_recipe": legacy_draft["recipe"],
        })
    return redirect(f"{reverse('recipes:index')}?language={language}")
