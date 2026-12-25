plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}

android {
    namespace = "com.horizon.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.horizon.app"
        minSdk = 28
        targetSdk = 35
        versionCode = 1
        versionName = "0.1.0"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    buildTypes {
        debug {
            buildConfigField("boolean", "SEAM_ENABLED", "true")
            manifestPlaceholders["seamEnabled"] = "true"
        }
        release {
            isMinifyEnabled = false
            buildConfigField("boolean", "SEAM_ENABLED", "false")
            manifestPlaceholders["seamEnabled"] = "false"
        }
        create("internal") {
            initWith(getByName("release"))
            isDebuggable = false
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
            matchingFallbacks += listOf("release", "debug")
            buildConfigField("boolean", "SEAM_ENABLED", "true")
            manifestPlaceholders["seamEnabled"] = "true"
        }
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
        }
    }
}

kotlin {
    jvmToolchain(17)
}

dependencies {
    implementation(project(":core:model"))
    implementation(project(":core:design"))
    implementation(project(":core:ui"))
    implementation(project(":core:network"))
    implementation(project(":core:session"))
    implementation(project(":core:storage"))
    implementation(project(":feature:lock"))
    implementation(project(":feature:onboarding"))
    implementation(project(":feature:settings"))
    implementation(libs.javax.inject)
    implementation(libs.androidx.core.ktx)
    implementation(libs.androidx.activity.compose)
    implementation(libs.androidx.work.runtime)
    implementation(libs.androidx.lifecycle.runtime.ktx)
    implementation(libs.androidx.lifecycle.process)
    implementation(libs.androidx.lifecycle.runtime.compose)
    implementation(platform(libs.androidx.compose.bom))
    implementation(libs.androidx.compose.ui)
    implementation(libs.androidx.compose.foundation)
    implementation(libs.androidx.compose.material3)
    implementation(libs.kotlinx.coroutines.android)
    testImplementation(libs.junit)
    testImplementation(libs.robolectric)
    testImplementation(platform(libs.androidx.compose.bom))
    testImplementation(libs.androidx.compose.ui.test.junit4)
}

abstract class CopyLoopbackCertificate : DefaultTask() {
    @get:InputFiles
    @get:PathSensitive(PathSensitivity.NONE)
    abstract val certificate: ConfigurableFileCollection

    @get:OutputDirectory
    abstract val outputDirectory: DirectoryProperty

    @TaskAction
    fun copyCertificate() {
        val output = outputDirectory.file("gateway-loopback.pem").get().asFile
        output.parentFile.mkdirs()
        val input = certificate.singleFile
        if (input.isFile) {
            input.copyTo(output, overwrite = true)
        } else {
            output.delete()
        }
    }
}

androidComponents {
    onVariants(selector().all()) { variant ->
        if (variant.buildType == "internal" || variant.buildType == "debug") {
            val variantName = variant.name.replaceFirstChar { it.uppercase() }
            val copy =
                tasks.register<CopyLoopbackCertificate>("copy${variantName}LoopbackCertificate") {
                    certificate.from(rootProject.layout.projectDirectory.file("../gateway/certs/dev-cert.pem"))
                    outputDirectory.set(layout.buildDirectory.dir("generated/loopback/${variant.name}"))
                }
            variant.sources.assets?.addGeneratedSourceDirectory(copy, CopyLoopbackCertificate::outputDirectory)
        }
    }
}
