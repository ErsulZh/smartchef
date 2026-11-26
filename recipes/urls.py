from django.urls import path
from . import views
from .editor import editor

app_name = "recipes"
urlpatterns = [
    path("", views.index, name="index"),
    path("cooking/", views.cooking, name="cooking"),
    path("save/", views.save_recipe, name="save_recipe"),
    path("saved/", views.saved_recipes, name="saved_recipes"),
    path("saved/<uuid:token>/", views.saved_recipe_detail, name="saved_recipe_detail"),
    path("saved/<uuid:token>/edit/", editor, name="edit_recipe"),
]
