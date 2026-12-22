package com.horizon.core.storage

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.attribute.PosixFilePermissions

internal fun writeSealedBlob(
    file: File,
    cipher: SecretCipher,
    plaintext: ByteArray,
) {
    val directory = checkNotNull(file.parentFile)
    directory.mkdirs()
    val sealed = cipher.encrypt(plaintext)
    val permissions = PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------"))
    val temp = Files.createTempFile(directory.toPath(), file.name, ".tmp", permissions)
    try {
        Files.write(temp, sealed)
        Files.move(temp, file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
    } finally {
        Files.deleteIfExists(temp)
    }
}
