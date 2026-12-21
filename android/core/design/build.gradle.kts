plugins {
    alias(libs.plugins.kotlin.jvm)
}

kotlin {
    jvmToolchain(17)
}

tasks.register<JavaExec>("dumpTokens") {
    group = "verification"
    description = "Exports Dusk theme tokens to JSON for contract verification."
    mainClass.set("com.horizon.design.TokenDumperKt")
    classpath = sourceSets["main"].runtimeClasspath
    val outputJson = layout.buildDirectory.file("tokens/theme-tokens.json")
    outputs.file(outputJson)
    args(outputJson.get().asFile.absolutePath)
}
