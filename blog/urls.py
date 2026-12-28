from django.urls import path

from . import views

# The 'uslug' (Bengali-safe slug) converter is registered once in config/urls.py.

urlpatterns = [
    path('blog/', views.blog_list, name='blog_list'),
    path('blog/<uslug:slug>/', views.blog_detail, name='blog_detail'),
]
