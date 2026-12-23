package com.blueair.android.link

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.nio.charset.StandardCharsets
import java.util.concurrent.atomic.AtomicBoolean

data class DiscoveredPeer(
    val deviceId: String,
    val deviceName: String,
    val host: String,
    val port: Int,
    val source: String,
) {
    val key: String get() = if (deviceId.isNotBlank()) deviceId else "$host:$port"
}

/**
 * Discovers Windows / desktop Blue Air Link servers on local Wi-Fi via:
 * 1) Android `NsdManager` for `_blueair._tcp.`
 * 2) UDP LAN broadcast beacon on port 8767
 */
class LinkDiscovery(
    context: Context,
    private val scope: CoroutineScope,
) {
    private val appContext = context.applicationContext
    private val nsdManager = appContext.getSystemService(Context.NSD_SERVICE) as? NsdManager
    private val wifiManager = appContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager

    private val _peers = MutableStateFlow<List<DiscoveredPeer>>(emptyList())
    val peers: StateFlow<List<DiscoveredPeer>> = _peers.asStateFlow()

    private val scanningAtomic = AtomicBoolean(false)
    private val _scanning = MutableStateFlow(false)
    val scanning: StateFlow<Boolean> = _scanning.asStateFlow()

    private var discoveryListener: NsdManager.DiscoveryListener? = null
    private var multicastLock: WifiManager.MulticastLock? = null
    private var udpJob: Job? = null

    fun startDiscovery() {
        if (scanningAtomic.getAndSet(true)) return
        _scanning.value = true
        acquireMulticastLock()
        startNsdDiscovery()
        startUdpDiscovery()
    }

    fun stopDiscovery() {
        if (!scanningAtomic.getAndSet(false)) return
        _scanning.value = false
        stopNsdDiscovery()
        udpJob?.cancel()
        udpJob = null
        releaseMulticastLock()
    }

    fun refreshNow() {
        stopDiscovery()
        _peers.value = emptyList()
        startDiscovery()
    }

    private fun startNsdDiscovery() {
        val mgr = nsdManager ?: return
        val listener = object : NsdManager.DiscoveryListener {
            override fun onDiscoveryStarted(regType: String) {}

            override fun onServiceFound(serviceInfo: NsdServiceInfo) {
                resolveService(mgr, serviceInfo)
            }

            override fun onServiceLost(serviceInfo: NsdServiceInfo) {
                val name = serviceInfo.serviceName
                _peers.value = _peers.value.filterNot { it.deviceName == name }
            }

            override fun onDiscoveryStopped(serviceType: String) {}
            override fun onStartDiscoveryFailed(serviceType: String, errorCode: Int) {}
            override fun onStopDiscoveryFailed(serviceType: String, errorCode: Int) {}
        }
        discoveryListener = listener
        try {
            mgr.discoverServices(LinkEvents.MDNS_SERVICE_TYPE, NsdManager.PROTOCOL_DNS_SD, listener)
        } catch (_: Throwable) {
            discoveryListener = null
        }
    }

    @Suppress("DEPRECATION")
    private fun resolveService(mgr: NsdManager, info: NsdServiceInfo) {
        try {
            mgr.resolveService(
                info,
                object : NsdManager.ResolveListener {
                    override fun onResolveFailed(serviceInfo: NsdServiceInfo, errorCode: Int) {}

                    override fun onServiceResolved(resolved: NsdServiceInfo) {
                        val host = resolved.host?.hostAddress ?: return
                        val port = resolved.port.takeIf { it in 1..65535 } ?: LinkEvents.DEFAULT_LINK_PORT
                        val attrs = resolved.attributes
                        val deviceId = attrs["id"]?.toString(StandardCharsets.UTF_8)
                            ?: attrs["device_id"]?.toString(StandardCharsets.UTF_8)
                            ?: resolved.serviceName
                        val deviceName = attrs["name"]?.toString(StandardCharsets.UTF_8)
                            ?: attrs["device_name"]?.toString(StandardCharsets.UTF_8)
                            ?: resolved.serviceName
                        upsertPeer(
                            DiscoveredPeer(
                                deviceId = deviceId,
                                deviceName = deviceName,
                                host = host,
                                port = port,
                                source = "mDNS",
                            )
                        )
                    }
                },
            )
        } catch (_: Throwable) {
        }
    }

    private fun stopNsdDiscovery() {
        val listener = discoveryListener ?: return
        discoveryListener = null
        try {
            nsdManager?.stopServiceDiscovery(listener)
        } catch (_: Throwable) {
        }
    }

    private fun startUdpDiscovery() {
        udpJob?.cancel()
        udpJob = scope.launch(Dispatchers.IO) {
            var socket: DatagramSocket? = null
            try {
                socket = DatagramSocket(null).apply {
                    reuseAddress = true
                    broadcast = true
                    soTimeout = 1500
                    bind(InetSocketAddress(0))
                }
                val probe = """{"type":"blueair.discover","platform":"android"}""".toByteArray(StandardCharsets.UTF_8)
                val broadcastAddr = InetAddress.getByName("255.255.255.255")
                val recvBuf = ByteArray(2048)

                while (isActive && scanningAtomic.get()) {
                    try {
                        socket.send(DatagramPacket(probe, probe.size, broadcastAddr, LinkEvents.DEFAULT_UDP_DISCOVERY_PORT))
                    } catch (_: Throwable) {
                    }
                    val deadline = System.currentTimeMillis() + 2500L
                    while (isActive && System.currentTimeMillis() < deadline) {
                        val packet = DatagramPacket(recvBuf, recvBuf.size)
                        try {
                            socket.receive(packet)
                            val body = String(packet.data, 0, packet.length, StandardCharsets.UTF_8)
                            parseUdpBeacon(body, packet.address?.hostAddress.orEmpty())?.let { peer ->
                                upsertPeer(peer)
                            }
                        } catch (_: Throwable) {
                            break
                        }
                    }
                    delay(2500L)
                }
            } catch (_: Throwable) {
            } finally {
                try {
                    socket?.close()
                } catch (_: Throwable) {
                }
            }
        }
    }

    private fun parseUdpBeacon(raw: String, senderIp: String): DiscoveredPeer? {
        return try {
            val obj = JSONObject(raw)
            val host = obj.optString("host").ifBlank { senderIp }
            if (host.isBlank()) return null
            val port = obj.optInt("port", LinkEvents.DEFAULT_LINK_PORT).takeIf { it in 1..65535 }
                ?: LinkEvents.DEFAULT_LINK_PORT
            val deviceId = obj.optString("device_id").ifBlank { obj.optString("id") }
            val deviceName = obj.optString("device_name")
                .ifBlank { obj.optString("name") }
                .ifBlank { "Blue Air PC ($host)" }
            DiscoveredPeer(
                deviceId = deviceId.ifBlank { "$host:$port" },
                deviceName = deviceName,
                host = host,
                port = port,
                source = "UDP",
            )
        } catch (_: Throwable) {
            null
        }
    }

    private fun upsertPeer(peer: DiscoveredPeer) {
        val current = _peers.value.toMutableList()
        val idx = current.indexOfFirst { it.key == peer.key || (it.host == peer.host && it.port == peer.port) }
        if (idx >= 0) {
            current[idx] = peer
        } else {
            current.add(peer)
        }
        _peers.value = current
    }

    private fun acquireMulticastLock() {
        try {
            if (multicastLock == null) {
                multicastLock = wifiManager?.createMulticastLock("BlueAirLinkNsd")?.apply {
                    setReferenceCounted(false)
                }
            }
            if (multicastLock?.isHeld == false) {
                multicastLock?.acquire()
            }
        } catch (_: Throwable) {
        }
    }

    private fun releaseMulticastLock() {
        try {
            if (multicastLock?.isHeld == true) {
                multicastLock?.release()
            }
        } catch (_: Throwable) {
        }
    }
}
