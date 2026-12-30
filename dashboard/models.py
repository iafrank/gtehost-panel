from django.db import models
import random


class MinecraftServer(models.Model):
    STATUS_CHOICES = [
        ('stopped', 'Apagado'),
        ('starting', 'Iniciando'),
        ('running', 'En línea'),
        ('stopping', 'Deteniendo'),
        ('crashed', 'Crasheado'),
    ]

    name = models.CharField(max_length=100, default='SERVER-MINIPC')
    node_id = models.CharField(max_length=40, default='#GTE-MINIPC-01')
    ip_address = models.CharField(max_length=100, default='192.168.1.100')
    port = models.IntegerField(default=25565)
    software = models.CharField(max_length=50, default='Paper')
    version = models.CharField(max_length=30, default='1.21.4')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='stopped')

    # Recursos y telemetría
    ram_allocated_gb = models.IntegerField(default=4)
    ram_used_mb = models.IntegerField(default=0)
    cpu_percent = models.FloatField(default=0.0)
    tps = models.FloatField(default=20.0)

    # Conexión al agente real
    use_remote_agent = models.BooleanField(default=False)
    remote_api_url = models.CharField(max_length=255, default='http://127.0.0.1:5000')
    remote_api_token = models.CharField(max_length=128, blank=True, default='')

    # Opciones de server.properties
    motd = models.CharField(max_length=200, default='¡Bienvenidos a GTEHOST Server!')
    max_players = models.IntegerField(default=20)
    gamemode = models.CharField(max_length=20, default='survival')
    difficulty = models.CharField(max_length=20, default='normal')
    whitelist_enabled = models.BooleanField(default=False)
    cracked_enabled = models.BooleanField(default=False)
    pvp_enabled = models.BooleanField(default=True)
    command_blocks = models.BooleanField(default=False)
    allow_flight = models.BooleanField(default=False)
    spawn_animals = models.BooleanField(default=True)
    spawn_monsters = models.BooleanField(default=True)
    spawn_npcs = models.BooleanField(default=True)
    allow_nether = models.BooleanField(default=True)
    force_gamemode = models.BooleanField(default=False)
    spawn_protection = models.IntegerField(default=16)

    # Respaldos, automatización y progresión
    auto_backup = models.BooleanField(default=False)
    auto_shutdown_minutes = models.IntegerField(default=0)
    world_border_size = models.IntegerField(default=10000)
    blocked_items = models.TextField(blank=True, default='[]')

    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.name} ({self.ip_address}:{self.port})"

    @property
    def address(self):
        return f"{self.ip_address}:{self.port}"

    def generate_server_properties_text(self):
        lines = [
            "# Minecraft server properties - Generado por GTEHOST Panel",
            f"motd={self.motd}",
            f"server-port={self.port}",
            f"max-players={self.max_players}",
            f"gamemode={self.gamemode}",
            f"difficulty={self.difficulty}",
            f"white-list={'true' if self.whitelist_enabled else 'false'}",
            f"online-mode={'false' if self.cracked_enabled else 'true'}",
            f"pvp={'true' if self.pvp_enabled else 'false'}",
            f"enable-command-block={'true' if self.command_blocks else 'false'}",
            f"allow-flight={'true' if self.allow_flight else 'false'}",
            f"spawn-animals={'true' if self.spawn_animals else 'false'}",
            f"spawn-monsters={'true' if self.spawn_monsters else 'false'}",
            f"spawn-npcs={'true' if self.spawn_npcs else 'false'}",
            f"allow-nether={'true' if self.allow_nether else 'false'}",
            f"force-gamemode={'true' if self.force_gamemode else 'false'}",
            f"spawn-protection={self.spawn_protection}",
            "view-distance=10",
            "simulation-distance=10",
            "level-name=world",
        ]
        return "\n".join(lines) + "\n"

    def ensure_initial_data(self):
        if not self.files.exists():
            defaults = [
                ('eula.txt', False, '# Al cambiar eula=true aceptas el EULA de Mojang\neula=true\n'),
                ('server.properties', False, self.generate_server_properties_text()),
                ('ops.json', False, '[]\n'),
                ('whitelist.json', False, '[]\n'),
                ('banned-players.json', False, '[]\n'),
                ('banned-ips.json', False, '[]\n'),
                ('bukkit.yml', False, 'settings:\n  allow-end: true\n  warn-on-overload: true\n  connection-throttle: 4000\n'),
                ('spigot.yml', False, 'config-version: 12\nsettings:\n  bungeecord: false\n  save-user-cache-on-stop-only: false\n'),
                ('plugins', True, ''),
                ('plugins/README.txt', False, 'Coloca tus plugins .jar de Paper/Spigot en esta carpeta.\n'),
                ('mods', True, ''),
                ('world', True, ''),
                ('logs', True, ''),
                ('logs/latest.log', False, '[00:00:00 INFO]: Registro inicial creado por GTEHOST Panel.\n'),
            ]
            for path, is_dir, content in defaults:
                ServerFile.objects.get_or_create(
                    server=self, path=path,
                    defaults={'is_dir': is_dir, 'content': content}
                )

        if not self.worlds.exists():
            seed = str(random.randint(100000000000, 999999999999))
            ServerWorld.objects.create(server=self, name='world', dimension='overworld', seed=seed, size_mb=124.6)
            ServerWorld.objects.create(server=self, name='world_nether', dimension='nether', seed=seed, size_mb=42.3)
            ServerWorld.objects.create(server=self, name='world_the_end', dimension='end', seed=seed, size_mb=18.9)

        if not self.logs.exists():
            ServerLog.objects.create(
                server=self, level='INFO',
                message=f'Servidor {self.name} ({self.software} {self.version}) inicializado en GTEHOST Panel.'
            )


class ServerLog(models.Model):
    LEVEL_CHOICES = [('INFO', 'INFO'), ('WARN', 'WARN'), ('ERROR', 'ERROR'), ('CMD', 'CMD')]
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='logs')
    level = models.CharField(max_length=10, choices=LEVEL_CHOICES, default='INFO')
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']


class PlayerEntry(models.Model):
    LIST_CHOICES = [
        ('online', 'Conectado'),
        ('whitelist', 'Lista Blanca'),
        ('op', 'Operador'),
        ('banned', 'Baneado'),
        ('banned_ip', 'IP Baneada'),
    ]
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='players')
    username = models.CharField(max_length=64)
    list_type = models.CharField(max_length=20, choices=LIST_CHOICES)
    reason = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('server', 'username', 'list_type')
        ordering = ['username']


class ServerFile(models.Model):
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='files')
    path = models.CharField(max_length=255)
    is_dir = models.BooleanField(default=False)
    content = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('server', 'path')
        ordering = ['-is_dir', 'path']


class ServerWorld(models.Model):
    DIMENSION_CHOICES = [
        ('overworld', 'Overworld'),
        ('nether', 'Nether'),
        ('end', 'The End'),
        ('custom', 'Personalizado'),
    ]
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='worlds')
    name = models.CharField(max_length=100)
    dimension = models.CharField(max_length=20, choices=DIMENSION_CHOICES, default='overworld')
    seed = models.CharField(max_length=64, blank=True, default='')
    world_type = models.CharField(max_length=30, default='default')
    size_mb = models.FloatField(default=48.5)
    hardcore = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('server', 'name')
        ordering = ['id']


class ServerBackup(models.Model):
    TYPE_CHOICES = [('manual', 'Manual'), ('auto', 'Automático')]
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='backups')
    name = models.CharField(max_length=120)
    size_mb = models.FloatField(default=64.0)
    backup_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='manual')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']


class ScheduledTask(models.Model):
    ACTION_CHOICES = [
        ('restart', 'Reiniciar servidor'),
        ('backup', 'Crear respaldo'),
        ('command', 'Ejecutar comando'),
        ('announcement', 'Anuncio en pantalla'),
        ('border_expand', 'Expandir borde del mundo'),
    ]
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='tasks')
    name = models.CharField(max_length=100)
    action_type = models.CharField(max_length=30, choices=ACTION_CHOICES)
    payload = models.CharField(max_length=255, blank=True, default='')
    run_time = models.CharField(max_length=5, default='05:00')  # HH:MM
    days = models.CharField(max_length=40, default='all')  # 'all' o 'mon,wed,sat'
    enabled = models.BooleanField(default=True)
    last_run = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['run_time', 'id']


class ModPreset(models.Model):
    """Etapas o paquetes de mods/plugins (ej: Semana 1, Semana 2 Tecnología)."""
    server = models.ForeignKey(MinecraftServer, on_delete=models.CASCADE, related_name='presets')
    name = models.CharField(max_length=100)
    folder = models.CharField(max_length=20, default='mods')
    files_json = models.TextField(default='[]')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']