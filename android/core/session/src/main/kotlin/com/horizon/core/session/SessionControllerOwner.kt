package com.horizon.core.session

/**
 * Application-scoped holder of the [SessionController], mirroring AuthControllerOwner
 * in :feature:lock. View models resolve it from the Application context.
 */
interface SessionControllerOwner {
    val sessionController: SessionController
}
