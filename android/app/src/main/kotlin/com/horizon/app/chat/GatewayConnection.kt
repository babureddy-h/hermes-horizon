package com.horizon.app.chat

import android.content.Context
import com.horizon.app.BuildConfig
import java.net.URL
import java.security.KeyStore
import java.security.cert.CertificateFactory
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.TrustManagerFactory

internal class GatewayConnection(context: Context) {
    private val loopbackTrust by lazy {
        runCatching {
            val certificate =
                context.assets.open("gateway-loopback.pem").use {
                    CertificateFactory.getInstance("X.509").generateCertificate(it)
                }
            val store =
                KeyStore.getInstance(KeyStore.getDefaultType()).apply {
                    load(null)
                    setCertificateEntry("loopback", certificate)
                }
            val trust =
                TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).apply {
                    init(store)
                }
            SSLContext.getInstance("TLS").apply { init(null, trust.trustManagers, null) }.socketFactory
        }.getOrNull()
    }

    fun open(url: URL): HttpsURLConnection {
        val connection = url.openConnection() as HttpsURLConnection
        if (BuildConfig.SEAM_ENABLED && url.host in setOf("127.0.0.1", "localhost")) {
            loopbackTrust?.let { connection.sslSocketFactory = it }
        }
        return connection
    }
}
