package io.github.kariusnocr.kas

import android.content.ContentResolver
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.DocumentsContract
import io.flutter.plugin.common.MethodCall
import io.flutter.plugin.common.MethodChannel
import java.io.ByteArrayOutputStream

/**
 * Native Android SAF handler (`io.github.kariusnocr.kas/saf`) per ADR-009.
 *
 * Uses direct `DocumentsContract` + `ContentResolver.query` cursors (fast enumeration) and
 * chunked byte I/O so large files never OOM across the platform channel.
 */
class SafChannelHandler(private val context: Context) : MethodChannel.MethodCallHandler {
    companion object {
        const val CHANNEL_NAME = "io.github.kariusnocr.kas/saf"
        private const val MIME_DIR = DocumentsContract.Document.MIME_TYPE_DIR
    }

    override fun onMethodCall(call: MethodCall, result: MethodChannel.Result) {
        try {
            when (call.method) {
                "persistTreePermission" -> {
                    val rawUri = call.argument<String>("treeUri")
                        ?: return result.error("INVALID_ARG", "treeUri required", null)
                    val uri = Uri.parse(rawUri)
                    val flags = Intent.FLAG_GRANT_READ_URI_PERMISSION or
                        Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    context.contentResolver.takePersistableUriPermission(uri, flags)
                    result.success(true)
                }

                "listChildren" -> {
                    val treeUri = Uri.parse(requireArg(call, "treeUri"))
                    val relPath = call.argument<String>("relPath") ?: ""
                    val docId = resolveRelPathToDocumentId(treeUri, relPath)
                        ?: return result.error("NOT_FOUND", "SAF folder not found: $relPath", null)
                    result.success(listDirectChildren(treeUri, docId, relPath))
                }

                "statEntry" -> {
                    val treeUri = Uri.parse(requireArg(call, "treeUri"))
                    val relPath = requireArg(call, "relPath")
                    result.success(statByRelPath(treeUri, relPath))
                }

                "readChunk" -> {
                    val treeUri = Uri.parse(requireArg(call, "treeUri"))
                    val relPath = requireArg(call, "relPath")
                    val offset = (call.argument<Number>("offset") ?: 0).toLong()
                    val length = (call.argument<Number>("length") ?: 262144).toInt()
                    val docId = resolveRelPathToDocumentId(treeUri, relPath)
                        ?: return result.error("NOT_FOUND", "SAF file not found: $relPath", null)
                    val docUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, docId)
                    val bytes = readChunkFromUri(context.contentResolver, docUri, offset, length)
                    result.success(bytes)
                }

                "createFolder" -> {
                    val treeUri = Uri.parse(requireArg(call, "treeUri"))
                    val relPath = requireArg(call, "relPath")
                    val entry = ensureFolderPath(treeUri, relPath)
                    result.success(entry)
                }

                else -> result.notImplemented()
            }
        } catch (e: SecurityException) {
            result.error("PERMISSION_DENIED", e.message, null)
        } catch (e: Exception) {
            result.error("SAF_ERROR", e.message, null)
        }
    }

    private fun requireArg(call: MethodCall, name: String): String =
        call.argument<String>(name) ?: throw IllegalArgumentException("Missing argument: $name")

    private fun resolveRelPathToDocumentId(treeUri: Uri, relPath: String): String? {
        var currentId = DocumentsContract.getTreeDocumentId(treeUri)
        if (relPath.isEmpty()) return currentId
        for (segment in relPath.split("/").filter { it.isNotEmpty() }) {
            val children = listDirectChildren(treeUri, currentId, "")
            val match = children.firstOrNull { it["name"] == segment } ?: return null
            currentId = match["id"] as String
        }
        return currentId
    }

    private fun statByRelPath(treeUri: Uri, relPath: String): Map<String, Any?>? {
        val parts = relPath.split("/").filter { it.isNotEmpty() }
        if (parts.isEmpty()) return null
        val parentRel = parts.dropLast(1).joinToString("/")
        val targetName = parts.last()
        val parentId = resolveRelPathToDocumentId(treeUri, parentRel) ?: return null
        return listDirectChildren(treeUri, parentId, parentRel)
            .firstOrNull { it["name"] == targetName }
    }

    private fun listDirectChildren(
        treeUri: Uri,
        parentDocId: String,
        parentRel: String,
    ): List<Map<String, Any?>> {
        val childrenUri = DocumentsContract.buildChildDocumentsUriUsingTree(treeUri, parentDocId)
        val projection = arrayOf(
            DocumentsContract.Document.COLUMN_DOCUMENT_ID,
            DocumentsContract.Document.COLUMN_DISPLAY_NAME,
            DocumentsContract.Document.COLUMN_MIME_TYPE,
            DocumentsContract.Document.COLUMN_SIZE,
            DocumentsContract.Document.COLUMN_LAST_MODIFIED,
        )
        val out = mutableListOf<Map<String, Any?>>()
        context.contentResolver.query(childrenUri, projection, null, null, null)?.use { cursor ->
            while (cursor.moveToNext()) {
                val id = cursor.getString(0) ?: continue
                val name = cursor.getString(1) ?: continue
                val mime = cursor.getString(2) ?: "application/octet-stream"
                val size = if (cursor.isNull(3)) 0L else cursor.getLong(3)
                val modMs = if (cursor.isNull(4)) null else cursor.getLong(4)
                val isFolder = mime == MIME_DIR
                val rel = if (parentRel.isEmpty()) name else "$parentRel/$name"
                out.add(
                    mapOf(
                        "id" to id,
                        "rel_path" to rel,
                        "name" to name,
                        "is_folder" to isFolder,
                        "mime_type" to mime,
                        "size_bytes" to if (isFolder) 0L else size,
                        "modified_ms" to modMs,
                    )
                )
            }
        }
        return out
    }

    private fun ensureFolderPath(treeUri: Uri, relPath: String): Map<String, Any?> {
        var currentId = DocumentsContract.getTreeDocumentId(treeUri)
        val built = mutableListOf<String>()
        for (segment in relPath.split("/").filter { it.isNotEmpty() }) {
            built.add(segment)
            val existing = listDirectChildren(treeUri, currentId, built.dropLast(1).joinToString("/"))
                .firstOrNull { it["name"] == segment && it["is_folder"] == true }
            if (existing != null) {
                currentId = existing["id"] as String
            } else {
                val parentUri = DocumentsContract.buildDocumentUriUsingTree(treeUri, currentId)
                val createdUri = DocumentsContract.createDocument(
                    context.contentResolver,
                    parentUri,
                    MIME_DIR,
                    segment,
                ) ?: throw IllegalStateException("Failed to create SAF folder: $segment")
                currentId = DocumentsContract.getDocumentId(createdUri)
            }
        }
        return mapOf(
            "id" to currentId,
            "rel_path" to built.joinToString("/"),
            "name" to built.last(),
            "is_folder" to true,
            "mime_type" to MIME_DIR,
            "size_bytes" to 0L,
            "modified_ms" to System.currentTimeMillis(),
        )
    }

    private fun readChunkFromUri(
        resolver: ContentResolver,
        docUri: Uri,
        offset: Long,
        length: Int,
    ): ByteArray {
        resolver.openInputStream(docUri)?.use { stream ->
            var skipped = 0L
            while (skipped < offset) {
                val n = stream.skip(offset - skipped)
                if (n <= 0) break
                skipped += n
            }
            val buffer = ByteArray(minOf(length, 65536))
            val out = ByteArrayOutputStream()
            var remaining = length
            while (remaining > 0) {
                val read = stream.read(buffer, 0, minOf(buffer.size, remaining))
                if (read <= 0) break
                out.write(buffer, 0, read)
                remaining -= read
            }
            return out.toByteArray()
        }
        return ByteArray(0)
    }
}
