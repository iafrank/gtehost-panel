from django.contrib import admin
from .models import (
    MinecraftServer, ServerLog, PlayerEntry,
    ServerFile, ServerWorld, ServerBackup,
    ScheduledTask, ModPreset,
)

admin.site.register(MinecraftServer)
admin.site.register(ServerLog)
admin.site.register(PlayerEntry)
admin.site.register(ServerFile)
admin.site.register(ServerWorld)
admin.site.register(ServerBackup)
admin.site.register(ScheduledTask)
admin.site.register(ModPreset)