[app]
title = Hopspace
package.name = hopspace
package.domain = org.hopspace
source.dir = .
source.include_exts = py
version = 0.1
requirements = python3,pygame,cryptography,pyserial,rns
orientation = landscape
fullscreen = 1
android.permissions = INTERNET,ACCESS_NETWORK_STATE,ACCESS_WIFI_STATE,CHANGE_WIFI_MULTICAST_STATE
android.api = 34
android.minapi = 24
android.archs = arm64-v8a

[buildozer]
log_level = 2
warn_on_root = 0
