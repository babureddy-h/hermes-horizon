package com.horizon.feature.settings

import com.horizon.core.session.DeviceRole
import com.horizon.core.session.MeshAccessState

internal class MeshConsentConfirmation {
    var pending: Boolean = false
        private set

    fun request(access: MeshAccessState) {
        pending = access.role == DeviceRole.OWNER && !access.enabled
    }

    fun dismiss() {
        pending = false
    }

    fun consume(): Boolean = pending.also { dismiss() }
}
