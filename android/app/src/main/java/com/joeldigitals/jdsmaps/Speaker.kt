package com.joeldigitals.jdsmaps

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import java.util.Locale

/** Speaks directions with the most natural German voice of the phone and turns music down meanwhile. */
class Speaker(context: Context) {
    private val audio = context.getSystemService(AudioManager::class.java)
    private val sound = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ASSISTANCE_NAVIGATION_GUIDANCE)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
        .setAudioAttributes(sound).build()
    private var ready = false
    private var waiting: String? = null
    private lateinit var tts: TextToSpeech

    init {
        tts = TextToSpeech(context) { status -> if (status == TextToSpeech.SUCCESS) prepare() }
    }

    private fun prepare() {
        tts.setAudioAttributes(sound)
        tts.language = Locale.GERMANY
        val voices = try { tts.voices.orEmpty() } catch (e: Exception) { emptySet<Voice>() }
        voices.filter {
            it.locale.language in listOf("de", "deu") && TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED !in it.features.orEmpty()
        }.maxWithOrNull(
            // A voice on the phone also works without a connection.
            compareBy<Voice> { !it.isNetworkConnectionRequired }.thenBy { it.quality }
                .thenBy { it.locale.country in listOf("DE", "DEU") }.thenBy { it.name.endsWith("-local") }
        )?.let { tts.voice = it }
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) = Unit
            override fun onDone(id: String?) { audio.abandonAudioFocusRequest(focus) }
            override fun onStop(id: String?, interrupted: Boolean) { audio.abandonAudioFocusRequest(focus) }
            @Deprecated("Deprecated in Java")
            override fun onError(id: String?) { audio.abandonAudioFocusRequest(focus) }
        })
        ready = true
        waiting?.let(::speak)
        waiting = null
    }

    fun speak(text: String) {
        if (!ready) { waiting = text; return }
        audio.requestAudioFocus(focus)
        tts.speak(text, TextToSpeech.QUEUE_FLUSH, null, "direction")
    }

    /** Music gets quieter while the page itself speaks with the natural voice. */
    fun duck(on: Boolean) { if (on) audio.requestAudioFocus(focus) else audio.abandonAudioFocusRequest(focus) }

    fun hush() { waiting = null; if (ready) tts.stop(); duck(false) }
    fun close() = tts.shutdown()
}
