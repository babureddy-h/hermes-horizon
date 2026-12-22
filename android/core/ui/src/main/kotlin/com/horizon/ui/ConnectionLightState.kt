package com.horizon.ui

/** Display states for the paired shell's gateway light (S06 #14, R-004). */
enum class ConnectionLightState {
    CHECKING,
    CONNECTED,
    UNSTABLE,
    OFFLINE,
}
