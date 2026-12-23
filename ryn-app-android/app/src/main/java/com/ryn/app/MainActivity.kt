package com.ryn.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.DownloadManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import android.webkit.PermissionRequest
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import java.io.File
import kotlin.concurrent.thread

/**
 * Ryn لأندرويد: WebView فوق سيرفر Python محلي (Chaquopy) + llama-server للنماذج المحلية.
 * ملفات كود Ryn بتنتسخ من assets/ryn لمجلد التطبيق أول مرة (وبعد كل تحديث).
 */
class MainActivity : AppCompatActivity() {

    private lateinit var web: WebView
    private lateinit var status: TextView
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var pendingWebPermission: PermissionRequest? = null

    private val fileChooser = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
        val data = res.data
        val uris: Array<Uri>? = if (res.resultCode == RESULT_OK && data != null) {
            val clip = data.clipData
            when {
                clip != null -> Array(clip.itemCount) { clip.getItemAt(it).uri }
                data.data != null -> arrayOf(data.data!!)
                else -> null
            }
        } else null
        fileCallback?.onReceiveValue(uris)
        fileCallback = null
    }

    private val micPermission = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        val req = pendingWebPermission
        pendingWebPermission = null
        if (granted) req?.grant(req.resources) else req?.deny()
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        web = WebView(this)
        status = TextView(this).apply {
            text = "Ryn عم يشتغل..."
            setTextColor(0xFFE3E3E3.toInt())
            textSize = 16f
            gravity = android.view.Gravity.CENTER
        }
        val root = FrameLayout(this)
        root.setBackgroundColor(0xFF000000.toInt())
        root.addView(web, FrameLayout.LayoutParams(-1, -1))
        root.addView(status, FrameLayout.LayoutParams(-1, -1))
        setContentView(root)

        with(web.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            databaseEnabled = true
            mediaPlaybackRequiresUserGesture = false
            allowFileAccess = true
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            cacheMode = WebSettings.LOAD_DEFAULT
        }
        web.setBackgroundColor(0xFF000000.toInt())
        web.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                status.visibility = android.view.View.GONE
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?, callback: ValueCallback<Array<Uri>>?, params: FileChooserParams?
            ): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                return try {
                    fileChooser.launch(params!!.createIntent())
                    true
                } catch (e: Exception) {
                    fileCallback = null
                    false
                }
            }

            override fun onPermissionRequest(request: PermissionRequest) {
                runOnUiThread {
                    if (request.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) {
                        if (ContextCompat.checkSelfPermission(this@MainActivity, Manifest.permission.RECORD_AUDIO) ==
                            PackageManager.PERMISSION_GRANTED
                        ) request.grant(request.resources)
                        else {
                            pendingWebPermission = request
                            micPermission.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    } else request.deny()
                }
            }
        }
        web.setDownloadListener { url, ua, disp, mime, _ ->
            if (url.startsWith("http")) {
                val req = DownloadManager.Request(Uri.parse(url))
                    .setMimeType(mime)
                    .addRequestHeader("User-Agent", ua)
                    .setTitle(URLUtil.guessFileName(url, disp, mime))
                    .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                    .setDestinationInExternalPublicDir(
                        Environment.DIRECTORY_DOWNLOADS, URLUtil.guessFileName(url, disp, mime)
                    )
                (getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager).enqueue(req)
                Toast.makeText(this, "عم ينزّل الملف...", Toast.LENGTH_SHORT).show()
            }
        }

        // زر الرجوع: بيسكّر القائمة/الورقة المفتوحة أول، وبعدين بيطلع من التطبيق
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                web.evaluateJavascript(
                    "(function(){var d=document.querySelector('#drawer.on'),p=document.querySelector('#plusSheet.open'),s=document.querySelector('#sheet:not([hidden])');" +
                        "if(p){closePlus();return 1}if(s){closeSheet();return 1}if(d){closeDrawer();return 1}return 0})()"
                ) { r -> if (r != "1") finish() }
            }
        })

        askStorageAccess()
        startBackend()
    }

    /** إذن "الوصول لكل الملفات" عشان تقدر نقرا النماذج من مجلد RynModels */
    private fun askStorageAccess() {
        if (Build.VERSION.SDK_INT >= 30) {
            if (!Environment.isExternalStorageManager()) {
                Toast.makeText(this, "فعّل «السماح بإدارة كل الملفات» ليقدر Ryn يقرا النماذج من RynModels", Toast.LENGTH_LONG).show()
                try {
                    startActivity(
                        Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName"))
                    )
                } catch (e: Exception) {
                    startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
                }
            }
        } else if (ContextCompat.checkSelfPermission(this, Manifest.permission.READ_EXTERNAL_STORAGE) !=
            PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE, Manifest.permission.WRITE_EXTERNAL_STORAGE), 7)
        }
    }

    private fun startBackend() {
        thread(name = "ryn-backend") {
            try {
                val srcDir = File(filesDir, "ryn_src")
                syncAssets(srcDir)
                if (!Python.isStarted()) Python.start(AndroidPlatform(this))
                val llama = File(applicationInfo.nativeLibraryDir, "libllama_server.so").absolutePath
                val dataDir = File(filesDir, "ryn_data").absolutePath
                val url = Python.getInstance().getModule("ryn_android_entry")
                    .callAttr("start", srcDir.absolutePath, dataDir, llama).toString()
                runOnUiThread { web.loadUrl(url) }
            } catch (e: Throwable) {
                runOnUiThread { status.text = "تعذّر تشغيل Ryn:\n${e.message}" }
            }
        }
    }

    /** بينسخ assets/ryn لمجلد التطبيق إذا هاد أول تشغيل أو بعد تحديث التطبيق */
    private fun syncAssets(dest: File) {
        val stamp = packageManager.getPackageInfo(packageName, 0).lastUpdateTime.toString()
        val marker = File(dest, ".stamp")
        if (marker.exists() && marker.readText() == stamp) return
        dest.deleteRecursively()
        dest.mkdirs()
        copyAssetDir("ryn", dest)
        marker.writeText(stamp)
    }

    private fun copyAssetDir(path: String, dest: File) {
        val list = assets.list(path) ?: return
        if (list.isEmpty()) {            // ملف
            assets.open(path).use { input -> dest.outputStream().use { input.copyTo(it) } }
            return
        }
        dest.mkdirs()
        for (name in list) copyAssetDir("$path/$name", File(dest, name))
    }

    override fun onDestroy() {
        try {
            if (Python.isStarted()) Python.getInstance().getModule("ryn_android_entry").callAttr("stop")
        } catch (_: Throwable) {
        }
        super.onDestroy()
    }
}
