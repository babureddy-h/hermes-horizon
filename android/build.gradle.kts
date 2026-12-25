import io.gitlab.arturbosch.detekt.extensions.DetektExtension

plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.android.library) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.compose) apply false
    alias(libs.plugins.ktlint) apply false
    alias(libs.plugins.detekt) apply false
}

subprojects {
    apply(plugin = "org.jlleitschuh.gradle.ktlint")
    apply(plugin = "io.gitlab.arturbosch.detekt")

    extensions.configure<DetektExtension> {
        buildUponDefaultConfig = true
        parallel = true
    }

    configurations.configureEach {
        if (name.endsWith("RuntimeClasspath")) {
            exclude(group = "org.jetbrains", module = "annotations")
            if (project.name != "app") {
                exclude(group = "com.google.guava", module = "listenablefuture")
            }
            exclude(group = "androidx.profileinstaller", module = "profileinstaller")
            exclude(group = "com.google.code.findbugs", module = "jsr305")
        }
    }
}

tasks.register<Delete>("clean") {
    delete(rootProject.layout.buildDirectory)
}
