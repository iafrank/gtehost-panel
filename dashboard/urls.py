from django.urls import path
from . import views, views_gm

urlpatterns = [
    path('', views.hall, name='hall'),
    path('salir/', views.cerrar_sesion, name='salir'),
    path('servidores/', views.lista_servidores, name='servidores'),
    path('servidores/crear/', views.crear_servidor, name='crear_servidor'),
    path('servidores/<int:server_id>/eliminar/', views.eliminar_servidor, name='eliminar_servidor'),
    path('usuarios/crear/', views.crear_usuario, name='crear_usuario'),
    path('usuarios/<int:user_id>/eliminar/', views.eliminar_usuario, name='eliminar_usuario'),
    path('panel/', views.inicio_panel, name='panel'),
    path('panel/<int:server_id>/', views.inicio_panel, name='panel_server'),

    # Endpoints compatibles
    path('api/status/', views.actualizar_estado, name='api_status'),
    path('api/start/', views.iniciar_servidor, name='api_start'),
    path('api/stop/', views.detener_servidor, name='api_stop'),

    # API completa por servidor
    path('api/servers/<int:server_id>/status/', views.actualizar_estado, name='api_server_status'),
    path('api/servers/<int:server_id>/start/', views.iniciar_servidor, name='api_server_start'),
    path('api/servers/<int:server_id>/stop/', views.detener_servidor, name='api_server_stop'),
    path('api/servers/<int:server_id>/restart/', views.reiniciar_servidor, name='api_server_restart'),
    path('api/servers/<int:server_id>/logs/', views.api_logs, name='api_server_logs'),
    path('api/servers/<int:server_id>/command/', views.api_command, name='api_server_command'),
    path('api/servers/<int:server_id>/players/', views.api_players, name='api_server_players'),
    path('api/servers/<int:server_id>/config/', views.api_config, name='api_server_config'),
    path('api/servers/<int:server_id>/files/', views.api_files, name='api_server_files'),
    path('api/servers/<int:server_id>/worlds/', views.api_worlds, name='api_server_worlds'),
    path('api/servers/<int:server_id>/backups/', views.api_backups, name='api_server_backups'),
    path('api/versions/', views.api_versions, name='api_versions'),
    path('api/servers/<int:server_id>/addons/', views.api_addons, name='api_server_addons'),
    path('api/servers/<int:server_id>/addons/search/', views.api_addons_search, name='api_server_addons_search'),
    path('api/servers/<int:server_id>/addons/upload/', views.api_addons_upload, name='api_server_addons_upload'),
    path('api/servers/<int:server_id>/gm/', views_gm.api_gm_action, name='api_server_gm'),
    path('api/servers/<int:server_id>/progression/items/', views_gm.api_blocked_items, name='api_server_blocked_items'),
    path('api/servers/<int:server_id>/tasks/', views_gm.api_tasks, name='api_server_tasks'),
    path('api/servers/<int:server_id>/presets/', views_gm.api_presets, name='api_server_presets'),
    path('servers/<int:server_id>/modpack.zip', views_gm.download_modpack_zip, name='download_modpack_zip'),
]