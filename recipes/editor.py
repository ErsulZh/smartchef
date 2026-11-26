"""Lab 7, step 2: request form only; SavedRecipe is never changed here."""

from django.http import HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, render

from .models import SavedRecipe
from .recipe_format import RecipeFormatError, parse_recipe_json


COPY = {
    "kk": {"eyebrow": "ЗЕРТХАНАЛЫҚ №7 · БІР БАСҚАРЫЛАТЫН ӨЗГЕРІС", "title": "Рецептті бірге өзгертейік", "lead": "Бір өтініш → ұсынысты салыстыру → өз шешімің.", "saved": "САҚТАЛҒАН РЕЦЕПТ", "ingredients": "Құрамы", "steps": "Дайындау", "question": "Нені өзгертеміз?", "example": "Мысал: «Пештің орнына табада дайындауға бейімде».", "label": "Өзгерту өтініші", "button": "Ұсыныс алу", "saved_link": "Менің рецепттерім", "cook_link": "Дайындау режимі", "legacy": "Бұл ескі мәтіндік рецепт. Оны өзгертпейміз; №6 құрылымды рецептін таңда.", "invalid": "Өзгерісті 3–300 таңбамен жаз.", "received": "Сұрау қабылданды. Келесі қадамда ұсыныс бастапқы рецептпен салыстырылады; рецепт әлі өзгерген жоқ."},
    "ru": {"eyebrow": "ЛАБОРАТОРНАЯ №7 · ОДНО УПРАВЛЯЕМОЕ ИЗМЕНЕНИЕ", "title": "Изменим рецепт вместе", "lead": "Один запрос → сравнение предложения → ваше решение.", "saved": "СОХРАНЁННЫЙ РЕЦЕПТ", "ingredients": "Ингредиенты", "steps": "Приготовление", "question": "Что изменим?", "example": "Например: «Адаптируй приготовление в духовке для сковороды».", "label": "Запрос изменения", "button": "Получить предложение", "saved_link": "Мои рецепты", "cook_link": "Режим готовки", "legacy": "Это старый текстовый рецепт. Он не изменяется; выберите структурированный рецепт из №6.", "invalid": "Опишите изменение от 3 до 300 символов.", "received": "Запрос принят. На следующем этапе предложение будет сравнено с исходным рецептом; рецепт пока не изменён."},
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

    error = message = ""
    status = 200
    if request.method == "POST":
        instruction = request.POST.get("instruction", "").strip()
        if not recipe:
            error, status = COPY[language]["legacy"], 422
        elif not 3 <= len(instruction) <= 300:
            error, status = COPY[language]["invalid"], 400
        else:
            # Step 2 deliberately does not call the provider or write SavedRecipe.
            message = COPY[language]["received"]

    return render(request, "recipes/editor.html", {
        "language": language, "copy": COPY[language], "item": item,
        "recipe": recipe, "error": error, "message": message,
    }, status=status)
