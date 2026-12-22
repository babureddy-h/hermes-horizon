pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}

rootProject.name = "Horizon"

include(
    ":app",
    ":core:model",
    ":core:design",
    ":core:ui",
    ":core:network",
    ":core:session",
    ":core:storage",
    ":feature:lock",
    ":feature:onboarding",
    ":feature:settings",
)
