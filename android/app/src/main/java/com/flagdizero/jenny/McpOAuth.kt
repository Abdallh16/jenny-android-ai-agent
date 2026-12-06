package com.flagdizero.jenny

import android.content.Context
import android.content.Intent
import android.net.Uri
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.TimeUnit

/**
 * OAuth for remote MCP servers, the way the MCP authorization spec describes it:
 * resource metadata (RFC 9728) -> authorization server metadata (RFC 8414/OIDC) ->
 * dynamic client registration (RFC 7591) when offered -> authorization code + PKCE in the
 * real browser -> redirect back into the app -> tokens kept in the encrypted store and refreshed.
 *
 * The browser step uses Chrome on purpose: it is the user's own session, and it avoids the
 * embedded-webview sign-in block that Google and some other providers apply.
 */
object McpOAuth {
    const val SCHEME = "kira"
    const val HOST = "oauth"
    const val REDIRECT = "$SCHEME://$HOST"

    private val http = OkHttpClient.Builder()
        .followRedirects(false).followSslRedirects(false).connectTimeout(15, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).callTimeout(40, TimeUnit.SECONDS).build()
    private val json = "application/json".toMediaType()

    /** Thrown when a server wants OAuth before it will answer. */
    class AuthRequired(val resourceMetadata: String?) : IOException("This server needs you to sign in with OAuth.")

    data class Server(
        val authorize: String, val token: String, val register: String?,
        val scopes: String, val resource: String
    )

    private fun origin(url: String): String {
        val u = java.net.URL(url)
        require(u.protocol == "https") { "OAuth requires HTTPS" }
        return u.protocol + "://" + u.host + (if (u.port > 0) ":" + u.port else "")
    }

    private fun getJson(url: String, bearer: String = ""): JSONObject? = try {
        origin(url)
        val rb = Request.Builder().url(url).header("Accept", "application/json")
        if (bearer.isNotBlank()) rb.header("Authorization", "Bearer $bearer")
        http.newCall(rb.get().build()).execute().use { r ->
            if (!r.isSuccessful) null else JSONObject(r.body?.string().orEmpty())
        }
    } catch (_: Exception) { null }

    /** Finds the authorization server for a protected MCP endpoint. */
    fun discover(serverUrl: String): Server? {
        val base = origin(serverUrl)
        val path = java.net.URL(serverUrl).path.trimEnd('/')
        val candidates = mutableListOf(
            base + "/.well-known/oauth-protected-resource" + path,
            base + "/.well-known/oauth-protected-resource"
        )
        var asUrl: String? = null
        var scopes = ""
        var resource = serverUrl
        for (c in candidates) {
            val rm = getJson(c) ?: continue
            val list = rm.optJSONArray("authorization_servers")
            if (list != null && list.length() > 0) { asUrl = list.optString(0); }
            val sc = rm.optJSONArray("scopes_supported")
            if (sc != null) scopes = (0 until sc.length()).joinToString(" ") { sc.optString(it) }
            rm.optString("resource").takeIf { it.isNotBlank() }?.let { resource = it }
            if (asUrl != null) break
        }
        val issuer = asUrl ?: base
        val asBase = try { origin(issuer) } catch (_: Exception) { return null }
        val asPath = try { java.net.URL(issuer).path.trimEnd('/') } catch (_: Exception) { "" }
        val metaUrls = listOf(
            asBase + "/.well-known/oauth-authorization-server" + asPath,
            asBase + "/.well-known/openid-configuration" + asPath,
            asBase + "/.well-known/oauth-authorization-server",
            asBase + "/.well-known/openid-configuration"
        )
        for (m in metaUrls) {
            val md = getJson(m) ?: continue
            val auth = md.optString("authorization_endpoint")
            val tok = md.optString("token_endpoint")
            if (auth.isBlank() || tok.isBlank()) continue
            try { origin(auth); origin(tok) } catch (_: Exception) { continue }
            val reg = md.optString("registration_endpoint").ifBlank { null }
            val sc = md.optJSONArray("scopes_supported")
            if (sc != null) scopes = (0 until sc.length()).joinToString(" ") { sc.optString(it) }
            return Server(auth, tok, reg, scopes, resource)
        }
        return null
    }

    private fun b64(b: ByteArray) = android.util.Base64.encodeToString(b, android.util.Base64.URL_SAFE or android.util.Base64.NO_WRAP or android.util.Base64.NO_PADDING)

    /** Registers this app with the authorization server, when it allows dynamic registration. */
    private fun register(s: Server): Pair<String, String> {
        val reg = s.register ?: return "" to ""
        origin(reg)
        val body = JSONObject()
            .put("client_name", "Kira")
            .put("redirect_uris", org.json.JSONArray().put(REDIRECT))
            .put("grant_types", org.json.JSONArray().put("authorization_code").put("refresh_token"))
            .put("response_types", org.json.JSONArray().put("code"))
            .put("token_endpoint_auth_method", "none")
            .toString()
        return try {
            http.newCall(Request.Builder().url(reg).header("Content-Type", "application/json").post(body.toRequestBody(json)).build()).execute().use { r ->
                if (!r.isSuccessful) return "" to ""
                val j = JSONObject(r.body?.string().orEmpty())
                j.optString("client_id") to j.optString("client_secret")
            }
        } catch (_: Exception) { "" to "" }
    }

    /**
     * Starts the flow: discovers, registers, opens Chrome. Returns a line for the user, or a plain
     * explanation when the server cannot be handled automatically.
     */
    fun start(ctx: Context, prefs: android.content.SharedPreferences, server: String, url: String, manualClientId: String = "", manualSecret: String = ""): String {
        val s = discover(url) ?: return "This server did not publish OAuth details, so it cannot be signed into automatically. " +
            "If it needs a token, ask the user to create one in the service's developer settings and save the server again with that token."
        var clientId = manualClientId
        var secret = manualSecret
        if (clientId.isBlank()) {
            val (id, sec) = register(s)
            clientId = id; secret = sec
        }
        if (clientId.isBlank()) return "This server needs a client id created by hand (it does not support automatic registration). " +
            "Tell the user to open ${s.authorize.substringBefore("/oauth")} and create an OAuth app with the redirect address $REDIRECT, then give you the client id and secret."
        val verifier = b64(ByteArray(48).also { SecureRandom().nextBytes(it) })
        val challenge = b64(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray()))
        val state = b64(ByteArray(18).also { SecureRandom().nextBytes(it) })
        val scope = s.scopes.ifBlank { "" }
        val authUrl = Uri.parse(s.authorize).buildUpon()
            .appendQueryParameter("response_type", "code")
            .appendQueryParameter("client_id", clientId)
            .appendQueryParameter("redirect_uri", REDIRECT)
            .appendQueryParameter("state", state)
            .appendQueryParameter("code_challenge", challenge)
            .appendQueryParameter("code_challenge_method", "S256")
            .apply { if (scope.isNotBlank()) appendQueryParameter("scope", scope) }
            .appendQueryParameter("resource", s.resource)
            .build()
        SecretStore(prefs).save("mcp_pending_oauth", JSONObject()
            .put("server", server).put("url", url).put("verifier", verifier).put("client_id", clientId)
            .put("client_secret", secret).put("token_endpoint", s.token).put("resource", s.resource).put("state", state).put("created_at", System.currentTimeMillis())
            .toString())
        // Il tentativo di aprire la pagina e' a perdere: da un servizio in
        // background Android 10 blocca l'avvio di un'Activity senza dirlo, e
        // `launchUrl` gira sul main dopo che questa funzione e' gia' tornata.
        // Quindi non si dice mai «aperta»: si da' il link, e a toccarlo e'
        // l'utente.
        android.os.Handler(android.os.Looper.getMainLooper()).post {
            try {
                androidx.browser.customtabs.CustomTabsIntent.Builder().build()
                    .apply { intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK) }
                    .launchUrl(ctx, authUrl)
            } catch (e: Exception) {
                android.util.Log.w("McpOAuth", "Could not open the sign-in page: ${e.message}")
            }
        }
        return "WAITING FOR THE USER: $server needs them to sign in. I tried to open the page but " +
            "cannot confirm it appeared, so do NOT say it was opened. Give the user this sign-in " +
            "link to tap, as a link, and tell them you are waiting on them:\n$authUrl\n" +
            "Stop here. Continue only when the app reports that sign-in worked; the server's tools " +
            "appear only then."
    }

    /** Called when the browser redirects back into the app. Returns a line for the chat. */
    fun complete(ctx: Context, prefs: android.content.SharedPreferences, secrets: SecretStore, uri: Uri): String {
        val state = uri.getQueryParameter("state").orEmpty()
        val code = uri.getQueryParameter("code").orEmpty()
        val error = uri.getQueryParameter("error").orEmpty()
        val pending = secrets.load("mcp_pending_oauth")
        if (pending.isBlank()) return "Got a sign-in callback but no pending request; ignoring it."
        val p = try { JSONObject(pending) } catch (_: Exception) { return "Could not read the pending sign-in." }
        if (state.isBlank() || state != p.optString("state")) return "Invalid OAuth state; ignored."
        if (System.currentTimeMillis() - p.optLong("created_at") > 600_000) return "Sign-in expired. Start again."
        if (error.isNotBlank()) {
            secrets.save("mcp_pending_oauth", "")
            return "The sign-in was refused (${error}). Try again, or use a token instead."
        }
        if (code.isBlank()) return "The sign-in came back without a code; try again."
        if (state != p.optString("state")) return "The sign-in came back with the wrong state; ignored for safety."
        val server = p.optString("server")
        val form = listOf(
            "grant_type" to "authorization_code",
            "code" to code,
            "redirect_uri" to REDIRECT,
            "client_id" to p.optString("client_id"),
            "code_verifier" to p.optString("verifier"),
            "resource" to p.optString("resource")
        ).joinToString("&") { (k, v) -> "$k=" + URLEncoder.encode(v, "UTF-8") }
        return try {
            val req = Request.Builder().url(p.optString("token_endpoint"))
                .header("Content-Type", "application/x-www-form-urlencoded")
                .post(form.toRequestBody("application/x-www-form-urlencoded".toMediaType()))
            val secret = p.optString("client_secret")
            if (secret.isNotBlank()) req.header("Authorization", okhttp3.Credentials.basic(p.optString("client_id"), secret))
            http.newCall(req.build()).execute().use { r ->
                val text = r.body?.string().orEmpty()
                if (!r.isSuccessful) return "The token exchange failed (HTTP ${r.code})."
                val j = JSONObject(text)
                val access = j.optString("access_token")
                if (access.isBlank()) return "The server did not return an access token."
                val expiresIn = j.optLong("expires_in", 3600)
                val stored = JSONObject()
                    .put("access_token", access)
                    .put("refresh_token", j.optString("refresh_token"))
                    .put("expires_at", System.currentTimeMillis() + expiresIn * 1000 - 60_000)
                    .put("token_endpoint", p.optString("token_endpoint"))
                    .put("client_id", p.optString("client_id"))
                    .put("client_secret", p.optString("client_secret"))
                    .put("resource", p.optString("resource"))
                secrets.save("mcp_oauth_$server", stored.toString())
                secrets.save("mcp_pending_oauth", "")
                "✅ تم تسجيل الدخول لـ $server. أدواته هتظهر في رسالتك الجاية."
            }
        } catch (e: Exception) {
            "The token exchange failed: ${e.message?.take(160)}"
        }
    }

    /** A usable access token for a server, refreshed when it is about to expire. */
    fun accessToken(secrets: SecretStore, server: String): String {
        val raw = try { secrets.load("mcp_oauth_$server") } catch (_: Exception) { "" }
        if (raw.isBlank()) return ""
        val j = try { JSONObject(raw) } catch (_: Exception) { return "" }
        val expires = j.optLong("expires_at", 0)
        if (System.currentTimeMillis() < expires) return j.optString("access_token")
        val refresh = j.optString("refresh_token")
        if (refresh.isBlank()) return ""
        val form = listOf(
            "grant_type" to "refresh_token",
            "refresh_token" to refresh,
            "client_id" to j.optString("client_id"),
            "resource" to j.optString("resource")
        ).joinToString("&") { (k, v) -> "$k=" + URLEncoder.encode(v, "UTF-8") }
        return try {
            val req = Request.Builder().url(j.optString("token_endpoint"))
                .header("Content-Type", "application/x-www-form-urlencoded")
                .post(form.toRequestBody("application/x-www-form-urlencoded".toMediaType()))
            val secret = j.optString("client_secret")
            if (secret.isNotBlank()) req.header("Authorization", okhttp3.Credentials.basic(j.optString("client_id"), secret))
            http.newCall(req.build()).execute().use { r ->
                if (!r.isSuccessful) return ""
                val n = JSONObject(r.body?.string().orEmpty())
                val access = n.optString("access_token")
                if (access.isBlank()) return ""
                j.put("access_token", access)
                if (n.optString("refresh_token").isNotBlank()) j.put("refresh_token", n.optString("refresh_token"))
                j.put("expires_at", System.currentTimeMillis() + n.optLong("expires_in", 3600) * 1000 - 60_000)
                secrets.save("mcp_oauth_$server", j.toString())
                access
            }
        } catch (_: Exception) { "" }
    }

    fun isSignedIn(secrets: SecretStore, server: String): Boolean =
        try { secrets.load("mcp_oauth_$server").isNotBlank() } catch (_: Exception) { false }
}
