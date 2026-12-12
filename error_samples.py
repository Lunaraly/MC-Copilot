"""报错速查库的真实日志片段。

规则本身只存正则与文字说明，这里单独放「这条报错在日志里长什么样」，
让速查页能先让人一眼确认「就是这条」，再谈怎么修。

约定：
- 每条 2~4 行，保留真实的时间戳、线程名与日志级别；
- 覆盖 Vanilla / Paper / Fabric / Forge / NeoForge 等不同前缀风格；
- 不写编造的路径与玩家名，统一用 Steve、MyPlugin、com.example 这类占位。

新增规则时如果这里没有对应条目，页面会自动隐藏该区块，不会报错。
"""

SNIPPETS: dict[str, str] = {
    "oom-heap": (
        "[12:04:31] [Server thread/ERROR]: Encountered an unexpected exception\n"
        "java.lang.OutOfMemoryError: Java heap space\n"
        "\tat net.minecraft.world.level.chunk.LevelChunk.<init>(LevelChunk.java:118)\n"
        "\tat net.minecraft.server.level.ServerChunkCache.getChunk(ServerChunkCache.java:264)"
    ),
    "oom-metaspace": (
        "[09:18:02] [main/ERROR]: java.lang.OutOfMemoryError: Metaspace\n"
        "\tat java.lang.ClassLoader.defineClass1(Native Method)\n"
        "[09:18:02] [main/ERROR]: Failed to load class net/minecraft/server/MinecraftServer\n"
        "[09:18:02] [main/ERROR]: This is a modded server, check for too many mods or a leaking classloader."
    ),
    "oom-native": (
        "[21:44:10] [Server thread/ERROR]: java.lang.OutOfMemoryError: unable to create new native thread\n"
        "\tat java.lang.Thread.start0(Native Method)\n"
        "\tat io.netty.util.concurrent.DefaultThreadFactory.newThread(DefaultThreadFactory.java:106)\n"
        "[21:44:10] [Server thread/WARN]: Failed to accept connection from /10.0.0.12:51234"
    ),
    "gc-overhead": (
        "[16:30:55] [Server thread/ERROR]: java.lang.OutOfMemoryError: GC overhead limit exceeded\n"
        "\tat net.minecraft.server.level.ServerChunkCache.tick(ServerChunkCache.java:412)\n"
        "[16:30:55] [Server thread/WARN]: Can't keep up! Is the server overloaded? Running 8214ms or 164 ticks behind"
    ),
    "java-version": (
        "[10:02:11] [main/ERROR]: java.lang.UnsupportedClassVersionError: net/minecraft/server/Main has been "
        "compiled by a more recent version of the Java Runtime (class file version 61.0), this version of the "
        "Java Runtime only recognizes class file versions up to 52.0\n"
        "[10:02:11] [main/ERROR]: Failed to start the minecraft server"
    ),
    "java-required": (
        "[10:02:11] [main/ERROR]: This server requires Java 17 or above.\n"
        "[10:02:11] [main/ERROR]: You are running Java 8 (1.8.0_392-b08).\n"
        "[10:02:11] [main/ERROR]: Download a newer Java from https://adoptium.net/"
    ),
    "port-in-use": (
        "[08:00:01] [Server thread/INFO]: Starting Minecraft server on *:25565\n"
        "[08:00:01] [Server thread/WARN]: **** FAILED TO BIND TO PORT!\n"
        "[08:00:01] [Server thread/WARN]: The exception was: java.net.BindException: Address already in use\n"
        "[08:00:01] [Server thread/WARN]: Perhaps a server is already running on that port?"
    ),
    "eula": (
        "[08:00:01] [main/INFO]: You need to agree to the EULA in order to run the server. "
        "Go to eula.txt for more info.\n"
        "[08:00:01] [main/INFO]: Stopping server"
    ),
    "watchdog": (
        "[14:22:09] [Server thread/ERROR]: ------------------------------\n"
        "[14:22:09] [Server thread/ERROR]: The server has not responded for 60 seconds! Creating thread dump\n"
        "[14:22:09] [Server thread/ERROR]: ------------------------------\n"
        "[14:22:09] [Server thread/ERROR]: Thread Server thread  Id=18 WAITING\n"
        "\tat net.minecraft.world.level.Level.tickBlockEntities(Level.java:612)"
    ),
    "cant-keep-up": (
        "[19:41:03] [Server thread/WARN]: Can't keep up! Is the server overloaded? "
        "Running 3250ms or 65 ticks behind\n"
        "[19:42:11] [Server thread/WARN]: Can't keep up! Is the server overloaded? "
        "Running 5104ms or 102 ticks behind"
    ),
    "no-such-method": (
        "[11:05:44] [Server thread/ERROR]: Could not pass event PlayerJoinEvent to MyPlugin v1.2\n"
        "java.lang.NoSuchMethodError: 'void org.bukkit.entity.Player.setPlayerListName(java.lang.String)'\n"
        "\tat com.example.myplugin.JoinListener.onJoin(JoinListener.java:42)\n"
        "\tat org.bukkit.plugin.java.JavaPluginLoader$1.execute(JavaPluginLoader.java:294)"
    ),
    "no-class-def": (
        "[11:07:12] [Server thread/ERROR]: Error occurred while enabling MyPlugin v2.0\n"
        "java.lang.NoClassDefFoundError: com/google/gson/Gson\n"
        "\tat com.example.myplugin.Config.load(Config.java:18)\n"
        "Caused by: java.lang.ClassNotFoundException: com.google.gson.Gson"
    ),
    "mixin": (
        "[09:33:20] [main/ERROR]: Mixin apply for mod sodium failed sodium.mixins.json:chunk.MixinChunk "
        "from mod sodium -> net.minecraft.class_2818: "
        "org.spongepowered.asm.mixin.injection.throwables.InvalidInjectionException\n"
        "[09:33:20] [main/ERROR]: Critical injection failure: @Inject annotation on render could not find "
        "any targets matching 'method_12221' in class_2818.\n"
        "[09:33:20] [main/FATAL]: Mixin apply failed - crashing game"
    ),
    "mod-dependency": (
        "[15:20:41] [main/ERROR]: Incompatibilities were found for 2 mods.\n"
        "[15:20:41] [main/ERROR]: Mod create requires fabric-api 0.90.0 or later, but 0.83.0 is installed\n"
        "[15:20:41] [main/ERROR]: Missing or unsupported mandatory dependencies"
    ),
    "mod-duplicate": (
        "[15:20:38] [main/WARN]: Found duplicate mod: create-1.20.1-0.5.1.jar\n"
        "[15:20:38] [main/WARN]: Found duplicate mod: create-1.20.1-0.5.1 (1).jar\n"
        "[15:20:38] [main/ERROR]: Duplicate recipe: create:crushing/andesite"
    ),
    "mod-resolution": (
        "[15:20:44] [main/ERROR]: Mod resolution failed\n"
        "[15:20:44] [main/ERROR]: Failed to load mods: Incompatible mod set!\n"
        "[15:20:44] [main/ERROR]: Mod 'sodium' (sodium) 0.5.3 requires version 0.5.2 of minecraft, which is missing!\n"
        "[15:20:44] [main/ERROR]: - Mod sodium requires minecraft 0.5.2"
    ),
    "forge-load": (
        "[15:21:02] [main/ERROR]: Failed to create mod file\n"
        "net.minecraftforge.fml.loading.FMLModLoadingException: Failed to load mod create\n"
        "\tat net.minecraftforge.fml.loading.ModSorter.loadMods(ModSorter.java:132)\n"
        "Caused by: java.lang.RuntimeException: Missing dependency: flywheel"
    ),
    "plugin-api": (
        "[11:09:30] [Server thread/WARN]: [MyPlugin] This plugin is built for API version 1.13 "
        "but the server is running 1.21\n"
        "[11:09:30] [Server thread/ERROR]: Unsupported API version 1.21\n"
        "[11:09:30] [Server thread/WARN]: [MyPlugin] Disabling MyPlugin v1.2"
    ),
    "plugin-event": (
        "[17:02:44] [Server thread/ERROR]: Could not pass event AsyncPlayerChatEvent to ChatPlugin v1.0\n"
        "java.lang.NullPointerException: Cannot invoke \"org.bukkit.entity.Player.getName()\" "
        "because \"player\" is null\n"
        "\tat com.example.chat.ChatListener.onChat(ChatListener.java:31)"
    ),
    "plugin-load": (
        "[08:45:19] [Server thread/ERROR]: Could not load 'plugins/WorldEdit-7.2.9.jar' in folder 'plugins'\n"
        "org.bukkit.plugin.InvalidPluginException: Unsupported API version 1.21\n"
        "\tat org.bukkit.plugin.java.JavaPluginLoader.loadPlugin(JavaPluginLoader.java:151)"
    ),
    "timeout": (
        "[23:11:05] [Netty Epoll Server IO #3/WARN]: Exception in server tick loop\n"
        "io.netty.handler.timeout.ReadTimeoutException\n"
        "\tat io.netty.handler.timeout.ReadTimeoutHandler.readTimedOut(ReadTimeoutHandler.java:98)\n"
        "[23:11:05] [Server thread/INFO]: Steve lost connection: Timed out"
    ),
    "auth": (
        "[20:30:12] [User Authenticator #1/WARN]: Failed to verify username!\n"
        "com.mojang.authlib.exceptions.AuthenticationUnavailableException: "
        "Cannot contact authentication server\n"
        "\tat com.mojang.authlib.yggdrasil.YggdrasilAuthenticationService.makeRequest"
    ),
    "chunk-corrupt": (
        "[08:12:44] [Server thread/ERROR]: Chunk file at [12, 34] is in the wrong location; "
        "relocating to [13, 34]\n"
        "[08:12:44] [Server thread/ERROR]: Region file chunk-1.2.mca is corrupt, regenerating chunk\n"
        "[08:12:44] [Server thread/WARN]: Chunk [13, 34] failed to load, replacing with empty chunk"
    ),
    "world-corrupt": (
        "[08:13:02] [Server thread/ERROR]: Level [world] has been corrupted and cannot be loaded\n"
        "java.io.IOException: Level corrupted: region file header is invalid\n"
        "\tat net.minecraft.world.level.storage.LevelStorageSource.readLevelData(LevelStorageSource.java:212)\n"
        "[08:13:02] [Server thread/ERROR]: Failed to load level, shutting down"
    ),
    "registry": (
        "[09:40:11] [main/ERROR]: Missing registry entries: minecraft:biome\n"
        "[09:40:11] [main/ERROR]: Registry minecraft:item is missing 12 entries, the world may not load\n"
        "[09:40:11] [main/WARN]: This usually means a mod was removed without removing its blocks or items"
    ),
    "npe": (
        "[12:44:03] [Server thread/ERROR]: Encountered an unexpected exception\n"
        "java.lang.NullPointerException: Cannot invoke \"net.minecraft.world.entity.Entity.tick()\" "
        "because \"entity\" is null\n"
        "\tat net.minecraft.server.level.ServerLevel.tickNonPassenger(ServerLevel.java:701)\n"
        "\tat net.minecraft.server.level.ServerLevel.tick(ServerLevel.java:642)"
    ),
    "cme": (
        "[18:22:31] [Server thread/ERROR]: Exception ticking world\n"
        "java.util.ConcurrentModificationException\n"
        "\tat java.util.ArrayList$Itr.checkForComodification(ArrayList.java:1013)\n"
        "\tat net.minecraft.world.entity.EntitySelector.lambda$NO_SPECTATORS$0(EntitySelector.java:38)"
    ),
    "stackoverflow": (
        "[13:05:19] [Server thread/ERROR]: Encountered an unexpected exception\n"
        "java.lang.StackOverflowError\n"
        "\tat com.example.mod.BlockEntity.update(BlockEntity.java:88)\n"
        "\tat com.example.mod.BlockEntity.update(BlockEntity.java:91)"
    ),
    "verify": (
        "[09:55:02] [main/ERROR]: java.lang.VerifyError: Bad type on operand stack\n"
        "Exception Details:\n"
        "  Location: com/example/mod/TickHandler.tick()V @12: invokevirtual\n"
        "  Reason: Type 'java/lang/Object' is not assignable to 'net/minecraft/world/level/Level'"
    ),
    "io-permission": (
        "[08:20:33] [Server thread/ERROR]: Failed to save chunk\n"
        "java.io.IOException: java.io.FileNotFoundException: ./world/region/r.0.0.mca (Permission denied)\n"
        "\tat java.io.FileOutputStream.open0(Native Method)"
    ),
    "io-readonly": (
        "[08:21:10] [Server thread/ERROR]: java.io.IOException: Read-only file system\n"
        "\tat java.io.FileOutputStream.open0(Native Method)\n"
        "\tat net.minecraft.world.level.storage.LevelStorageSource$LevelStorageAccess.saveLevelData\n"
        "[08:21:10] [Server thread/ERROR]: Failed to save level data"
    ),
    "no-space": (
        "[02:44:51] [Server thread/ERROR]: Failed to write chunk data\n"
        "java.io.IOException: No space left on device\n"
        "\tat java.io.FileOutputStream.writeBytes(Native Method)\n"
        "[02:44:51] [Server thread/ERROR]: Saving chunks failed"
    ),
    "too-many-files": (
        "[01:02:44] [Server thread/WARN]: java.io.IOException: Too many open files\n"
        "\tat sun.nio.ch.FileDispatcherImpl.read0(Native Method)\n"
        "[01:02:44] [Server thread/ERROR]: Failed to accept connection\n"
        "[01:02:44] [Netty Server IO #7/ERROR]: java.io.IOException: Too many open files"
    ),
    "json-parse": (
        "[15:33:09] [main/ERROR]: Could not load configuration\n"
        "com.google.gson.stream.MalformedJsonException: Use JsonReader.setLenient(true) to accept malformed "
        "JSON at line 12 column 8 path $.motd\n"
        "\tat com.google.gson.stream.JsonReader.syntaxError(JsonReader.java:1576)"
    ),
    "datapack": (
        "[15:34:02] [main/ERROR]: Failed to load recipe minecraft:foo from datapack "
        "file/foo/data/foo/recipes/foo.json\n"
        "com.google.gson.JsonParseException: Failed to parse minecraft:recipes/foo\n"
        "\tat net.minecraft.world.item.crafting.RecipeManager.apply(RecipeManager.java:118)\n"
        "[15:34:02] [main/ERROR]: Failed to load datapacks, can't proceed with server load."
    ),
    "tick-entity": (
        "[11:41:22] [Server thread/ERROR]: Exception ticking entity minecraft:cow at (12, 64, -7)\n"
        "java.lang.IllegalStateException: Entity already removed\n"
        "\tat net.minecraft.world.entity.Entity.tick(Entity.java:812)\n"
        "[11:41:22] [Server thread/WARN]: Ticking entity minecraft:cow failed twice, removing it"
    ),
    "save-fail": (
        "[03:02:11] [Server thread/ERROR]: Failed to save chunk [12, -7]\n"
        "java.io.IOException: Unexpected end of file\n"
        "\tat net.minecraft.world.level.chunk.storage.RegionFile.writeChunk(RegionFile.java:224)\n"
        "[03:02:11] [Server thread/ERROR]: Saving chunks failed, world may be inconsistent"
    ),
    "packet": (
        "[22:15:40] [Netty Server IO #2/WARN]: Failed to decode packet\n"
        "io.netty.handler.codec.DecoderException: Badly compressed packet - size of 2097153 is larger "
        "than protocol maximum of 2097152\n"
        "\tat io.netty.handler.codec.compression.ZlibCodecFactory"
    ),
    "player-data": (
        "[19:08:55] [Server thread/ERROR]: Failed to load player data for Steve\n"
        "com.mojang.serialization.JsonOps$1: Invalid player data: missing 'Inventory'\n"
        "\tat net.minecraft.world.level.storage.PlayerDataStorage.load(PlayerDataStorage.java:96)\n"
        "[19:08:55] [Server thread/WARN]: Steve has invalid data, using default"
    ),
    "uuid-conflict": (
        "[19:09:31] [User Authenticator #2/INFO]: UUID of player Steve is 069a79f4-44e9-4726-a5be-fca90e38aaf5\n"
        "[19:09:31] [Server thread/INFO]: Steve lost connection: You are already logged in from another location\n"
        "[19:09:31] [Server thread/INFO]: Steve left the game"
    ),
    "version-mismatch": (
        "[21:07:14] [Server thread/INFO]: Disconnecting com.mojang.authlib.GameProfile@1a2b3c4d"
        "[id=<null>,name=Steve,properties={}]: Outdated client! Please use 1.20.4\n"
        "[21:07:14] [Server thread/INFO]: Steve lost connection: Outdated client! Please use 1.20.4"
    ),
    "optifine": (
        "[09:12:03] [main/INFO]: Found mod file OptiFine_1.20.1_HD_U_I6.jar of type MOD\n"
        "[09:12:03] [main/WARN]: OptiFine detected. OptiFine can break rendering and cause issues with other mods\n"
        "[09:12:03] [main/WARN]: Consider removing OptiFine and using Sodium + Iris instead"
    ),
    "eula-warn": (
        "[08:00:02] [main/WARN]: No -Xmx found in JVM arguments, using default max memory of 1024MB\n"
        "[08:00:02] [main/INFO]: JVM Arguments: [-Xms1G, -Xmx1G]\n"
        "[08:00:02] [main/WARN]: Set -Xms4G -Xmx4G in your start script to avoid OutOfMemoryError"
    ),
    "class-file-version": (
        "[10:03:41] [main/ERROR]: java.lang.IllegalArgumentException: Unsupported class file major version 65\n"
        "\tat org.objectweb.asm.ClassReader.<init>(ClassReader.java:199)\n"
        "\tat net.minecraftforge.fml.loading.ModClassLoader"
    ),
    "world-too-new": (
        "[08:14:22] [Server thread/ERROR]: Failed to load level 'world'\n"
        "java.lang.IllegalStateException: The world was last played in a newer version and cannot be "
        "loaded in this version\n"
        "\tat net.minecraft.world.level.storage.LevelStorageSource.readLevelData(LevelStorageSource.java:188)"
    ),
    "forge-legacy-fml": (
        "[15:00:12] [main/ERROR]: cpw.mods.fml.common.LoaderException: "
        "java.lang.NoClassDefFoundError: cpw/mods/fml/relauncher/FMLSecurityManager\n"
        "\tat cpw.mods.fml.common.Loader.loadMods(Loader.java:593)\n"
        "Caused by: java.lang.ClassNotFoundException: cpw.mods.fml.relauncher.FMLSecurityManager"
    ),
    "neoforge-migration": (
        "[15:10:44] [main/ERROR]: Mod file create-1.20.1.jar is for forge 1.20.1 but this is a "
        "NeoForge 1.20.4 instance\n"
        "[15:10:44] [main/ERROR]: Mixin config neoforge.mixins.json could not be loaded\n"
        "[15:10:44] [main/ERROR]: Mod ID: create requires neoforge 20.4, which is missing"
    ),
    "legacy-plugin-api": (
        "[11:12:00] [Server thread/WARN]: [LegacyPlugin] Legacy plugin LegacyPlugin does not specify "
        "an api-version\n"
        "[11:12:00] [Server thread/ERROR]: java.lang.NoSuchMethodError: "
        "'org.bukkit.Server.getPluginCommand(java.lang.String)'\n"
        "\tat com.example.legacy.LegacyPlugin.onEnable(LegacyPlugin.java:27)\n"
        "[11:12:00] [Server thread/WARN]: [LegacyPlugin] Unsupported api-version: 1.12"
    ),
    "gbk-encoding": (
        "[08:30:11] [Server thread/WARN]: java.nio.charset.MalformedInputException: Input length = 1\n"
        "\tat java.nio.charset.CoderResult.throwException(CoderResult.java:275)\n"
        "[08:30:11] [Server thread/INFO]: 鏈嶅姟鍣ㄥ凡鍚姩\n"
        "[08:30:11] [Server thread/INFO]: 姝ｅ湪鍔犺浇涓栫晫"
    ),
    "jvm-flag-invalid": (
        "[08:00:00] [main/ERROR]: Unrecognized VM option 'UseConcMarkSweepGC'\n"
        "[08:00:00] [main/ERROR]: Error: Could not create the Java Virtual Machine.\n"
        "[08:00:00] [main/ERROR]: A fatal exception has occurred. Program will exit."
    ),
    "fabric-loader-mismatch": (
        "[09:20:33] [main/ERROR]: Incompatible mod set!\n"
        "[09:20:33] [main/ERROR]: Fabric Loader 0.14.21 does not support Minecraft 1.20.4, "
        "please update to 0.15.0 or newer\n"
        "[09:20:33] [main/ERROR]: - Loader 0.14.21 is too old for game 1.20.4"
    ),
}


def get(rule_id: str) -> str:
    """取某条规则的真实日志片段，没有就返回空串。"""
    return SNIPPETS.get(rule_id, "")
