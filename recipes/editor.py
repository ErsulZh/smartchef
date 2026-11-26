"""Lab 7, step 3: server-validated session proposal; SavedRecipe is unchanged."""

import time
import uuid

from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render

from .editor_provider import is_demo, propose_edit
from .models import SavedRecipe
from .recipe_format import RecipeFormatError, parse_recipe_json, recipe_to_text


PENDING = "smartchef_edit_pending"
PENDING_TTL_SECONDS = 600

COPY = {
    "kk": {"eyebrow": "ЗЕРТХАНАЛЫҚ №7 · БІР БАСҚАРЫЛАТЫН ӨЗГЕРІС", "title": "Рецептті бірге өзгертейік", "lead": "Бір өтініш → ұсынысты салыстыру → өз шешімің.", "saved": "САҚТАЛҒАН РЕЦЕПТ", "ingredients": "Құрамы", "steps": "Дайындау", "question": "Нені өзгертеміз?", "example": "Мысал: «Пештің орнына табада дайындауға бейімде».", "label": "Өзгерту өтініші", "button": "Ұсыныс алу", "saved_link": "Менің рецепттерім", "cook_link": "Дайындау режимі", "legacy": "Бұл ескі мәтіндік рецепт. Оны өзгертпейміз; №6 құрылымды рецептін таңда.", "invalid": "Өзгерісті 3–300 таңбамен жаз.", "pending": "Алдымен ашық ұсынысты қабылда немесе бас тарт.", "received": "Ұсыныс әлі сақталған жоқ. Тек «Қабылдау» рецептті өзгертеді. Ұсыныс 10 минут жарамды.", "provider": "Ұсыныс алынбады немесе жауап пішімі қате. Бастапқы рецепт сақталды."},
    "ru": {"eyebrow": "ЛАБОРАТОРНАЯ №7 · ОДНО УПРАВЛЯЕМОЕ ИЗМЕНЕНИЕ", "title": "Изменим рецепт вместе", "lead": "Один запрос → сравнение предложения → ваше решение.", "saved": "СОХРАНЁННЫЙ РЕЦЕПТ", "ingredients": "Ингредиенты", "steps": "Приготовление", "question": "Что изменим?", "example": "Например: «Адаптируй приготовление в духовке для сковороды».", "label": "Запрос изменения", "button": "Получить предложение", "saved_link": "Мои рецепты", "cook_link": "Режим готовки", "legacy": "Это старый текстовый рецепт. Он не изменяется; выберите структурированный рецепт из №6.", "invalid": "Опишите изменение от 3 до 300 символов.", "pending": "Сначала примите или отклоните открытое предложение.", "received": "Предложение ещё не сохранено. Только «Принять» изменит рецепт. Предложение действует 10 минут.", "provider": "Не удалось получить предложение или формат ответа неверный. Исходный рецепт сохранён."},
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
                    raise RecipeFormatError("Candidate does not change the recipe.")
                request.session[PENDING] = {
                    "recipe_id": item.pk, "original": item.recipe,
                    "candidate": recipe_to_text(candidate), "instruction": instruction,
                    "token": str(uuid.uuid4()), "expires": time.time() + PENDING_TTL_SECONDS,
                }
                return redirect(f"{request.path}?language={language}")
            except Exception:
                error, status = COPY[language]["provider"], 422

    pending = request.session.get(PENDING)
    pending = pending if pending and pending.get("recipe_id") == item.pk else None
    candidate = None
    message = ""
    if pending:
        try:
            recipe = parse_recipe_json(pending["original"])
            candidate = parse_recipe_json(pending["candidate"])
            message = COPY[language]["received"]
        except (KeyError, RecipeFormatError):
            request.session.pop(PENDING, None)
            pending = None
    return render(request, "recipes/editor.html", {
        "language": language, "copy": COPY[language], "item": item,
        "recipe": recipe, "candidate": candidate, "pending": pending,
        "demo": is_demo(), "error": error, "message": message,
    }, status=status)
