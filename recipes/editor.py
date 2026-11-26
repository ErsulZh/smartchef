"""Lab 7 proposal lifecycle. Only a server-side pending proposal can change a recipe."""
import time
import uuid
from hmac import compare_digest

from django.conf import settings
from django.db import transaction
from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render

from .editor_provider import is_demo, propose_edit
from .models import SavedRecipe
from .recipe_format import RecipeFormatError, parse_recipe_json, recipe_to_text

PENDING = "smartchef_edit_pending"
UNDO = "smartchef_edit_undo"
PENDING_TTL_SECONDS = 600

COPY = {
    "kk": {"eyebrow":"ЗЕРТХАНАЛЫҚ №7 · БІР БАСҚАРЫЛАТЫН ӨЗГЕРІС","title":"Рецептті бірге өзгертейік","lead":"Бір өтініш → ұсынысты салыстыру → өз шешімің.","saved":"САҚТАЛҒАН РЕЦЕПТ","ingredients":"Құрамы","steps":"Дайындау","question":"Нені өзгертеміз?","example":"Мысал: «Пештің орнына табада дайындауға бейімде».","label":"Өзгерту өтініші","button":"Ұсыныс алу","saved_link":"Менің рецепттерім","cook_link":"Дайындау режимі","legacy":"Бұл ескі мәтіндік рецепт. Оны өзгертпейміз; №6 құрылымды рецептін таңда.","invalid":"Өзгерісті 3–300 таңбамен жаз.","pending":"Алдымен ашық ұсынысты қабылда немесе бас тарт.","received":"Ұсыныс әлі сақталған жоқ. Тек «Қабылдау» рецептті өзгертеді. Ұсыныс 10 минут жарамды.","provider":"Ұсыныс алынбады немесе жауап пішімі қате. Бастапқы рецепт сақталды.","stale":"Ұсыныс ескірді немесе басқа рецептке тиесілі. Бетті жаңарт.","accepted":"Өзгеріс қабылданды. Алдыңғы нұсқа бір рет қайтаруға сақталды.","rejected":"Ұсыныстан бас тартылды. Бастапқы рецепт өзгерген жоқ.","restored":"Алдыңғы нұсқа қалпына келтірілді.","accept":"Қабылдау","reject":"Бас тарту","undo":"Алдыңғы нұсқаға қайту"},
    "ru": {"eyebrow":"ЛАБОРАТОРНАЯ №7 · ОДНО УПРАВЛЯЕМОЕ ИЗМЕНЕНИЕ","title":"Изменим рецепт вместе","lead":"Один запрос → сравнение предложения → ваше решение.","saved":"СОХРАНЁННЫЙ РЕЦЕПТ","ingredients":"Ингредиенты","steps":"Приготовление","question":"Что изменим?","example":"Например: «Адаптируй приготовление в духовке для сковороды».","label":"Запрос изменения","button":"Получить предложение","saved_link":"Мои рецепты","cook_link":"Режим готовки","legacy":"Это старый текстовый рецепт. Он не изменяется; выберите структурированный рецепт из №6.","invalid":"Опишите изменение от 3 до 300 символов.","pending":"Сначала примите или отклоните открытое предложение.","received":"Предложение ещё не сохранено. Только «Принять» изменит рецепт. Предложение действует 10 минут.","provider":"Не удалось получить предложение или формат ответа неверный. Исходный рецепт сохранён.","stale":"Предложение устарело или относится к другому рецепту. Обновите страницу.","accepted":"Изменение принято. Предыдущая версия сохранена для однократного возврата.","rejected":"Предложение отклонено. Исходный рецепт не изменён.","restored":"Предыдущая версия восстановлена.","accept":"Принять","reject":"Отклонить","undo":"Вернуть предыдущую версию"},
}


def editor(request, token):
    if request.method not in {"GET", "POST"}:
        return HttpResponseNotAllowed(["GET", "POST"])
    language = request.GET.get("language", "kk")
    language = language if language in COPY else "kk"
    item = get_object_or_404(SavedRecipe, token=token)
    try:
        recipe = parse_recipe_json(item.recipe)
    except RecipeFormatError:
        recipe = None
    pending = request.session.get(PENDING)
    if pending and pending.get("expires", 0) < time.time():
        request.session.pop(PENDING, None)
        pending = None
    error = ""
    status = 200

    if request.method == "POST":
        action = request.POST.get("action", "propose")
        if action == "undo":
            undo = request.session.get(UNDO)
            supplied = request.POST.get("token", "")
            valid_undo = undo and undo.get("recipe_id") == item.pk and isinstance(undo.get("token"), str) and compare_digest(undo["token"], supplied)
            if not valid_undo:
                error, status = COPY[language]["stale"], 409
            elif not settings.SESSION_ENGINE.endswith(".db"):
                # This project uses Django's DB session backend; don't claim cache/cookie atomicity.
                error, status = COPY[language]["stale"], 409
            else:
                with transaction.atomic():
                    changed = SavedRecipe.objects.filter(pk=item.pk, recipe=undo["after"]).update(recipe=undo["before"])
                    if changed:
                        request.session.pop(UNDO, None)
                        request.session.pop(PENDING, None)
                        request.session.save()
                        return redirect(f"{request.path}?language={language}&state=restored")
                error, status = COPY[language]["stale"], 409
        elif action in {"accept", "reject"}:
            supplied = request.POST.get("token", "")
            valid = pending and pending.get("recipe_id") == item.pk and pending.get("expires", 0) >= time.time() and isinstance(pending.get("token"), str) and compare_digest(pending["token"], supplied)
            if not valid:
                error, status = COPY[language]["stale"], 409
            elif action == "reject":
                request.session.pop(PENDING, None)
                return redirect(f"{request.path}?language={language}&state=rejected")
            elif not settings.SESSION_ENGINE.endswith(".db"):
                error, status = COPY[language]["stale"], 409
            else:
                with transaction.atomic():
                    changed = SavedRecipe.objects.filter(pk=item.pk, recipe=pending["original"]).update(recipe=pending["candidate"])
                    if changed:
                        request.session[UNDO] = {"recipe_id": item.pk, "before": pending["original"], "after": pending["candidate"], "token": str(uuid.uuid4())}
                        request.session.pop(PENDING, None)
                        # Django's default database session participates in this transaction.
                        request.session.save()
                        return redirect(f"{request.path}?language={language}&state=accepted")
                request.session.pop(PENDING, None)
                error, status = COPY[language]["stale"], 409
        elif action != "propose":
            error, status = COPY[language]["stale"], 400
        else:
            instruction = request.POST.get("instruction", "").strip()
            if pending:
                error, status = COPY[language]["pending"], 409
            elif not recipe:
                error, status = COPY[language]["legacy"], 422
            elif not 3 <= len(instruction) <= 300:
                error, status = COPY[language]["invalid"], 400
            else:
                try:
                    candidate = parse_recipe_json(propose_edit(recipe, instruction, language))
                    if candidate == recipe:
                        raise RecipeFormatError("Candidate does not change recipe.")
                    request.session[PENDING] = {"recipe_id": item.pk, "original": item.recipe, "candidate": recipe_to_text(candidate), "instruction": instruction, "token": str(uuid.uuid4()), "expires": time.time() + PENDING_TTL_SECONDS}
                    return redirect(f"{request.path}?language={language}")
                except Exception:
                    error, status = COPY[language]["provider"], 422

    pending = request.session.get(PENDING)
    pending = pending if pending and pending.get("recipe_id") == item.pk else None
    candidate = None
    undo = request.session.get(UNDO)
    undo = undo if undo and undo.get("recipe_id") == item.pk and undo.get("after") == item.recipe else None
    message = COPY[language].get(request.GET.get("state", ""), "")
    if pending:
        try:
            recipe = parse_recipe_json(pending["original"])
            candidate = parse_recipe_json(pending["candidate"])
            message = COPY[language]["received"]
        except (KeyError, RecipeFormatError):
            request.session.pop(PENDING, None)
            pending = None
    return render(request, "recipes/editor.html", {"language": language, "copy": COPY[language], "item": item, "recipe": recipe, "candidate": candidate, "pending": pending, "undo": undo, "demo": is_demo(), "error": error, "message": message}, status=status)
