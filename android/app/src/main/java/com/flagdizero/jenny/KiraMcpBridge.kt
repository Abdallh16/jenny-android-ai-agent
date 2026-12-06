package com.flagdizero.jenny

import android.content.Context
import android.net.Uri
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.widget.Toast

/** Narrow Python bridge. Tokens never enter config.json or tool responses. */
class KiraMcpBridge(private val context: Context) {
    private val prefs = context.getSharedPreferences("kira_mcp", Context.MODE_PRIVATE)
    private val secrets = SecretStore(prefs)
    fun token(server: String): String = McpOAuth.accessToken(secrets, server).ifBlank { secrets.load("mcp_token_$server") }
    fun saveToken(server: String, token: String) = secrets.save("mcp_token_$server", token)
    fun status(server: String): String = if (McpOAuth.isSignedIn(secrets, server)) "OAuth saved" else if (secrets.load("mcp_token_$server").isNotBlank()) "Token saved" else "Not signed in"
    fun authorize(server: String, url: String, clientId: String): String = McpOAuth.start(context, prefs, server, url, clientId)
    fun remove(server: String) {
        secrets.save("mcp_token_$server", "")
        secrets.save("mcp_oauth_$server", "")
    }
    companion object {
        fun handle(context: Context, intent: Intent?): Boolean {
            val uri: Uri = intent?.data ?: return false
            if (uri.scheme != "kira" || uri.host != "oauth") return false
            Thread {
                val prefs = context.getSharedPreferences("kira_mcp", Context.MODE_PRIVATE)
                val result = try { McpOAuth.complete(context, prefs, SecretStore(prefs), uri) } catch (_: Exception) { "Sign-in could not be completed." }
                Handler(Looper.getMainLooper()).post { Toast.makeText(context, result, Toast.LENGTH_LONG).show() }
            }.start()
            return true
        }
    }
}
