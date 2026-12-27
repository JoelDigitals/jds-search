package com.joeldigitals.jdsmaps

import kotlin.math.PI
import kotlin.math.asinh
import kotlin.math.atan
import kotlin.math.floor
import kotlin.math.sinh
import kotlin.math.tan

/** The little of the Mapbox Vector Tile format that search and road names need. */
class VectorTile(data: ByteArray, wanted: Set<String>) {
    class Feature(val layer: String, val tags: Map<String, String>, val lines: List<FloatArray>, val extent: Int)

    val features = ArrayList<Feature>()

    init {
        Reader(data, 0, data.size).each { field, reader ->
            if (field == 3) layer(reader.bytes(), wanted) else reader.skip()
        }
    }

    private fun layer(reader: Reader, wanted: Set<String>) {
        var name = ""; var extent = 4096
        val keys = ArrayList<String>(); val values = ArrayList<String>(); val raw = ArrayList<Reader>()
        reader.each { field, r ->
            when (field) {
                1 -> name = r.text()
                2 -> raw.add(r.bytes())
                3 -> keys.add(r.text())
                4 -> values.add(value(r.bytes()))
                5 -> extent = r.number().toInt()
                else -> r.skip()
            }
        }
        if (name !in wanted) return
        for (feature in raw) {
            val tags = HashMap<String, String>(); var lines = emptyList<FloatArray>()
            feature.each { field, r ->
                when (field) {
                    2 -> { val list = r.bytes(); while (list.more()) { val k = list.number().toInt(); val v = list.number().toInt(); if (k < keys.size && v < values.size) tags[keys[k]] = values[v] } }
                    4 -> lines = geometry(r.bytes())
                    else -> r.skip()
                }
            }
            features.add(Feature(name, tags, lines, extent))
        }
    }

    private fun value(reader: Reader): String {
        var text = ""
        reader.each { field, r -> when (field) { 1 -> text = r.text(); 4, 5, 7 -> text = r.number().toString(); 6 -> { val n = r.number(); text = ((n ushr 1) xor -(n and 1)).toString() } else -> r.skip() } }
        return text
    }

    private fun geometry(reader: Reader): List<FloatArray> {
        val lines = ArrayList<FloatArray>(); var points = ArrayList<Float>(); var x = 0; var y = 0
        fun end() { if (points.isNotEmpty()) { lines.add(points.toFloatArray()); points = ArrayList() } }
        fun step(): Int { val n = reader.number().toInt(); return (n ushr 1) xor -(n and 1) }
        while (reader.more()) {
            val command = reader.number().toInt()
            if (command and 7 == 7) continue
            repeat(command ushr 3) {
                if (command and 7 == 1) end()
                x += step(); y += step(); points.add(x.toFloat()); points.add(y.toFloat())
            }
        }
        end()
        return lines
    }

    /** Protocol buffer fields. */
    private class Reader(val data: ByteArray, var at: Int, val end: Int) {
        private var kind = 0
        fun more() = at < end
        fun number(): Long { var shift = 0; var n = 0L; while (true) { val b = data[at++].toInt(); n = n or ((b and 127).toLong() shl shift); if (b >= 0) return n; shift += 7 } }
        fun bytes(): Reader { val size = number().toInt(); require(size >= 0 && at + size <= end); at += size; return Reader(data, at - size, at) }
        fun text(): String { val part = bytes(); return String(data, part.at, part.end - part.at, Charsets.UTF_8) }
        fun skip() { when (kind) { 0 -> number(); 1 -> at += 8; 2 -> bytes(); 5 -> at += 4; else -> throw IllegalArgumentException("tile") } }
        inline fun each(use: (Int, Reader) -> Unit) { while (more()) { val key = number().toInt(); kind = key and 7; use(key ushr 3, this) } }
    }
}

/** Web Mercator tiles. */
object Grid {
    fun x(lng: Double, z: Int) = (lng + 180) / 360 * (1 shl z)
    fun y(lat: Double, z: Int) = (1 - asinh(tan(lat * PI / 180)) / PI) / 2 * (1 shl z)
    fun lng(x: Double, z: Int) = x / (1 shl z) * 360 - 180
    fun lat(y: Double, z: Int) = atan(sinh(PI * (1 - 2 * y / (1 shl z)))) * 180 / PI
    fun cell(v: Double, z: Int) = floor(v).toInt().coerceIn(0, (1 shl z) - 1)
}

data class Box(val south: Double, val west: Double, val north: Double, val east: Double) {
    fun columns(z: Int) = Grid.cell(Grid.x(west, z), z)..Grid.cell(Grid.x(east, z), z)
    fun rows(z: Int) = Grid.cell(Grid.y(north, z), z)..Grid.cell(Grid.y(south, z), z)
    fun covers(z: Int, x: Int, y: Int) = x in columns(z) && y in rows(z)
}
