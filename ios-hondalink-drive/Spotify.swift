// SPDX-License-Identifier: GPL-3.0-only
import UIKit
import Security
#if !DRIVE_RENDER && !canImport(SpotifyiOS)
#error("The iPhone app requires the official SpotifyiOS SDK dependency")
#endif
#if canImport(SpotifyiOS) && !targetEnvironment(macCatalyst)
import SpotifyiOS
#endif

struct SpotifyPlayback {
    var title: String; var artist: String; var album: String
    var duration: Double; var elapsed: Double; var playing: Bool
    var canNext: Bool; var canPrevious: Bool
    var artwork: UIImage?
}

/// A transport boundary lets lifecycle tests exercise the production connection
/// logic without authorizing an account or pretending Spotify is on the Mac.
protocol SpotifyTransport: AnyObject {
    var connected: (() -> Void)? { get set }
    var failed: ((Error?) -> Void)? { get set }
    var playback: ((SpotifyPlayback) -> Void)? { get set }
    var issue: ((String) -> Void)? { get set }
    func authorize(_ completion: @escaping (Bool) -> Void)
    func connect(token: String)
    func disconnect()
    func refresh()
    func command(_ command: Int32)
}
protocol SpotifyTokenStorage {
    func read() -> String?
    func write(_ value: String?) -> Bool
}
struct SpotifyKeychain: SpotifyTokenStorage {
    private var query: [String: Any] {
        [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: "dev.hlauncher.hondalinkdrive.spotify", kSecAttrAccount as String: "app-remote"]
    }
    func read() -> String? {
        var query = query; query[kSecReturnData as String] = true; query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess, let data = result as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }
    func write(_ value: String?) -> Bool {
        let deleted = SecItemDelete(query as CFDictionary)
        guard let value else { return deleted == errSecSuccess || deleted == errSecItemNotFound }
        var query = query; query[kSecValueData as String] = Data(value.utf8)
        query[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(query as CFDictionary, nil) == errSecSuccess
    }
}

final class SpotifyConnection: NSObject {
    static let redirect = "hondalinkdrive://spotify-callback"
    enum Phase { case unconfigured, disconnected, authorizing, authorized, connecting, connected, failed }
    static func validClientID(_ value: String) -> Bool {
        value.count == 32 && value.unicodeScalars.allSatisfy { CharacterSet(charactersIn: "0123456789abcdefABCDEF").contains($0) }
    }
    static func acceptsCallback(_ url: URL) -> Bool {
        url.scheme?.lowercased() == "hondalinkdrive" && url.host?.lowercased() == "spotify-callback" && (url.path.isEmpty || url.path == "/") && url.user == nil && url.password == nil && url.port == nil
    }
    private let defaults: UserDefaults
    private let storage: SpotifyTokenStorage
    private let factory: (String) -> SpotifyTransport?
    private var transport: SpotifyTransport?
    private var token: String?
    private var isActive = false
    private var generation = UUID()
    private var retryCount = 0
    private var retry: DispatchWorkItem?
    private var timeout: DispatchWorkItem?
    private var authorizationDeadline: Date?
    private(set) var clientID: String
    private(set) var status: String
    private(set) var phase: Phase
    private(set) var playback: SpotifyPlayback?
    private(set) var lastFailure = ""
    var linked: Bool { token != nil }
    var changed: (() -> Void)?
    var log: ((String) -> Void)?
    var actionTitle: String {
        switch phase {
        case .authorizing: return "Finish Spotify authorization"
        case .authorized: return "Spotify authorized"
        case .connecting: return "Connecting to Spotify…"
        case .connected: return "Spotify connected"
        default: return linked ? "Reconnect Spotify" : "Connect Spotify"
        }
    }
    init(defaults: UserDefaults = .standard, storage: SpotifyTokenStorage = SpotifyKeychain(), factory: @escaping (String) -> SpotifyTransport? = SpotifyConnection.nativeTransport) {
        self.defaults = defaults; self.storage = storage; self.factory = factory
        clientID = defaults.string(forKey: "spotifyClientID") ?? ""
        token = storage.read()
        phase = clientID.isEmpty ? .unconfigured : .disconnected
        status = clientID.isEmpty ? "Add a Spotify Client ID to connect" : token == nil ? "Ready to connect Spotify" : "Spotify authorization saved"
        if let record = defaults.dictionary(forKey: "spotifyPendingAuthorization"), record["clientID"] as? String == clientID,
           let expiry = record["expires"] as? Double, expiry > Date().timeIntervalSince1970 {
            authorizationDeadline = Date(timeIntervalSince1970: expiry)
        }
        super.init()
    }
    static func nativeTransport(_ clientID: String) -> SpotifyTransport? {
        #if canImport(SpotifyiOS) && !targetEnvironment(macCatalyst)
        return NativeSpotifyTransport(clientID: clientID)
        #else
        return nil
        #endif
    }
    private func update(_ phase: Phase, _ message: String) {
        let different = self.phase != phase || status != message
        self.phase = phase; status = message
        if different { log?("Spotify: " + message) }
        changed?()
    }
    private func stopTransport() {
        generation = UUID(); timeout?.cancel(); timeout = nil; retry?.cancel(); retry = nil
        transport?.connected = nil; transport?.failed = nil; transport?.playback = nil; transport?.issue = nil
        transport?.disconnect(); transport = nil; playback = nil
    }
    private func clearPending() { authorizationDeadline = nil; defaults.removeObject(forKey: "spotifyPendingAuthorization") }
    @discardableResult func configure(_ value: String) -> Bool {
        let value = value.trimmingCharacters(in: .whitespacesAndNewlines)
        guard Self.validClientID(value) else { update(phase, "Use the 32-character Client ID, not the Client Secret"); return false }
        if value != clientID { unlink(); clientID = value; defaults.set(value, forKey: "spotifyClientID") }
        if phase != .connected { update(.disconnected, linked ? "Spotify authorization saved" : "Ready to connect Spotify") }
        return true
    }
    func unlink() {
        stopTransport(); clearPending(); token = nil; _ = storage.write(nil); lastFailure = ""
        update(.disconnected, "Spotify disconnected")
    }
    /// User action only: Spotify may resume the last track while authorizing.
    func authorize() {
        guard Self.validClientID(clientID) else { update(.unconfigured, "Add a Spotify Client ID first"); return }
        stopTransport(); retryCount = 0; lastFailure = ""
        guard let transport = factory(clientID) else { update(.failed, "Spotify connection is available in the iPhone build"); return }
        self.transport = transport
        authorizationDeadline = Date().addingTimeInterval(300)
        defaults.set(["clientID": clientID, "expires": authorizationDeadline!.timeIntervalSince1970], forKey: "spotifyPendingAuthorization")
        update(.authorizing, "Complete the connection in Spotify")
        transport.authorize { [weak self] opened in
            guard let self, !opened, self.authorizationDeadline != nil else { return }
            self.clearPending(); self.update(.failed, "Install Spotify on this iPhone, then connect again")
        }
    }
    /// Only allow SDK-defined error names into UI/logs, never raw OAuth URLs.
    static func callbackError(_ value: String?) -> String {
        let known = ["access_denied", "unknown_error", "invalid_client", "invalid_request", "invalid_scope", "unauthorized_client", "unsupported_response_type", "server_error", "temporarily_unavailable"]
        return value.flatMap { known.contains($0) ? $0 : nil } ?? "invalid_response"
    }
    @discardableResult func handle(_ url: URL) -> Bool {
        guard Self.acceptsCallback(url) else { return false }
        guard let deadline = authorizationDeadline, deadline > Date() else {
            clearPending()
            if !linked { update(.failed, "Spotify callback had no current authorization request. Tap Connect Spotify again.") }
            return true
        }
        clearPending()
        // App Remote returns access_token or error in the URL fragment/query.
        // Parsing here also works when iOS recreates the process for the callback.
        let components = URLComponents(url: url, resolvingAgainstBaseURL: false)
        let query = components?.queryItems ?? []
        let fragment = URLComponents(string: "https://callback.invalid/?" + (components?.fragment ?? ""))?.queryItems ?? []
        let items = query + fragment
        let tokens = items.filter { $0.name == "access_token" }.compactMap(\.value)
        let errors = items.filter { $0.name == "error" }.compactMap(\.value)
        guard errors.isEmpty, tokens.count == 1, let value = tokens.first, !value.isEmpty else {
            lastFailure = "Authorization: " + Self.callbackError(errors.first)
            stopTransport(); update(.failed, "Spotify authorization failed (\(Self.callbackError(errors.first))). Check the dashboard's bundle ID, redirect URI and allowed account."); return true
        }
        stopTransport(); token = value; retryCount = 0; lastFailure = ""
        let saved = storage.write(value)
        update(.authorized, saved ? "Spotify authorized · waiting for the live player" : "Spotify authorized for this session; Keychain storage failed")
        if isActive { connect() }
        return true
    }
    func becameActive() {
        isActive = true
        expireAuthorization()
        // Do not use an old token while a new authorization is returning.
        guard authorizationDeadline == nil else { return }
        retryCount = 0; connect()
    }
    func enteredBackground() {
        isActive = false; stopTransport()
        if authorizationDeadline != nil { update(.authorizing, "Complete the connection in Spotify") }
        else if linked { update(.authorized, "Spotify authorized · live player paused while Drive is in the background") }
    }
    private func connect() {
        guard isActive, authorizationDeadline == nil, let token, Self.validClientID(clientID), phase != .connecting, phase != .connected else { return }
        stopTransport()
        guard let transport = factory(clientID) else { update(.failed, "Spotify connection is available in the iPhone build"); return }
        self.transport = transport
        let expected = generation
        transport.connected = { [weak self] in
            guard let self, self.generation == expected, self.isActive else { return }
            self.timeout?.cancel(); self.timeout = nil; self.retryCount = 0; self.lastFailure = ""
            self.update(.connected, "Spotify connected · waiting for playback metadata")
            self.transport?.refresh()
        }
        transport.playback = { [weak self] state in
            guard let self, self.generation == expected, self.isActive, self.phase == .connected else { return }
            self.playback = state; self.update(.connected, "Spotify connected")
        }
        transport.failed = { [weak self] error in
            guard let self, self.generation == expected else { return }
            self.connectionFailed(error)
        }
        transport.issue = { [weak self] message in
            guard let self, self.generation == expected else { return }
            self.update(self.phase, message)
        }
        update(.connecting, "Spotify authorized · connecting to its live player…")
        let timeout = DispatchWorkItem { [weak self] in
            guard let self, self.generation == expected, self.phase == .connecting else { return }
            self.connectionFailed(NSError(domain: "DriveSpotifyConnection", code: -1))
        }
        self.timeout = timeout; DispatchQueue.main.asyncAfter(deadline: .now()+8, execute: timeout)
        transport.connect(token: token)
    }
    static func errorCodes(_ error: Error?) -> String {
        guard let error = error as NSError? else { return "connection_closed" }
        // Whitelist identifier characters; never emit descriptions/userInfo that
        // can contain callback URLs, access tokens, or account details.
        let safe = CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-")
        let domain = String(error.domain.unicodeScalars.filter { safe.contains($0) }.prefix(80))
        var result = "\(domain) \(error.code)"
        if let cause = error.userInfo[NSUnderlyingErrorKey] as? NSError {
            let domain = String(cause.domain.unicodeScalars.filter { safe.contains($0) }.prefix(80))
            result += " / \(domain) \(cause.code)"
        }
        return result
    }
    private func connectionFailed(_ error: Error?) {
        lastFailure = Self.errorCodes(error); stopTransport()
        update(.failed, "Spotify authorized, but live connection failed (\(lastFailure)). Play a song in Spotify, return to Drive, then reconnect.")
        guard isActive, linked, retryCount < 2 else { return }
        retryCount += 1
        let expected = generation
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.generation == expected, self.isActive else { return }
            self.retry = nil; self.connect()
        }
        retry = work; DispatchQueue.main.asyncAfter(deadline: .now()+Double(retryCount), execute: work)
    }
    func reconnect() {
        if !linked { authorize(); return }
        guard phase != .connecting && phase != .connected else { refresh(); return }
        clearPending(); retryCount = 0; connect()
    }
    private func expireAuthorization() {
        if let deadline = authorizationDeadline, deadline <= Date() {
            clearPending(); update(.failed, "Spotify authorization timed out. Tap Connect Spotify again.")
        }
    }
    func refresh() { expireAuthorization(); if phase == .connected { transport?.refresh() } }
    func command(_ command: Int32) { if phase == .connected && playback != nil { transport?.command(command) } }
}

#if canImport(SpotifyiOS) && !targetEnvironment(macCatalyst)
private final class NativeSpotifyTransport: NSObject, SpotifyTransport, SPTAppRemoteDelegate, SPTAppRemotePlayerStateDelegate {
    var connected: (() -> Void)?
    var failed: ((Error?) -> Void)?
    var playback: ((SpotifyPlayback) -> Void)?
    var issue: ((String) -> Void)?
    private let remote: SPTAppRemote
    private var state: SpotifyPlayback?
    private var trackURI = ""
    private var active = true
    private var reading = false
    init(clientID: String) {
        let config = SPTConfiguration(clientID: clientID, redirectURL: URL(string: SpotifyConnection.redirect)!)
        remote = SPTAppRemote(configuration: config, logLevel: .none)
        super.init(); remote.delegate = self
    }
    func authorize(_ completion: @escaping (Bool) -> Void) { remote.authorizeAndPlayURI("", completionHandler: completion) }
    func connect(token: String) { remote.connectionParameters.accessToken = token; remote.connect() }
    func disconnect() {
        active = false; remote.playerAPI?.delegate = nil; remote.delegate = nil; remote.disconnect(); state = nil
    }
    func refresh() {
        guard active, remote.isConnected, !reading else { return }
        reading = true
        remote.playerAPI?.getPlayerState { [weak self] result, error in
            guard let self, self.active else { return }
            self.reading = false
            if let state = result as? SPTAppRemotePlayerState { self.receive(state) }
            else if let error { self.issue?("Spotify playback read failed (\(SpotifyConnection.errorCodes(error)))") }
        }
    }
    func command(_ command: Int32) {
        guard active, remote.isConnected, let state else { return }
        let callback: SPTAppRemoteCallback = { [weak self] _, error in
            if let error { self?.issue?("Spotify playback command failed (\(SpotifyConnection.errorCodes(error)))") }
            self?.refresh()
        }
        if command == 2 { state.playing ? remote.playerAPI?.pause(callback) : remote.playerAPI?.resume(callback) }
        else if command == 4 && state.canNext { remote.playerAPI?.skip(toNext: callback) }
        else if command == 5 && state.canPrevious { remote.playerAPI?.skip(toPrevious: callback) }
    }
    private func receive(_ value: SPTAppRemotePlayerState) {
        guard active else { return }
        let track = value.track; let newTrack = trackURI != track.uri
        state = SpotifyPlayback(title: track.name, artist: track.artist.name, album: track.album.name,
                                duration: Double(track.duration)/1000, elapsed: Double(value.playbackPosition)/1000,
                                playing: !value.isPaused, canNext: value.playbackRestrictions.canSkipNext,
                                canPrevious: value.playbackRestrictions.canSkipPrevious, artwork: newTrack ? nil : state?.artwork)
        trackURI = track.uri; playback?(state!)
        guard newTrack else { return }
        let uri = track.uri
        remote.imageAPI?.fetchImage(forItem: track, with: CGSize(width: 480, height: 480)) { [weak self] result, _ in
            guard let self, self.active, self.trackURI == uri else { return }
            self.state?.artwork = result as? UIImage
            if let state = self.state { self.playback?(state) }
        }
    }
    func appRemoteDidEstablishConnection(_ appRemote: SPTAppRemote) {
        guard active else { return }
        remote.playerAPI?.delegate = self
        remote.playerAPI?.subscribe(toPlayerState: { [weak self] _, error in
            if let error { self?.issue?("Spotify playback subscription failed (\(SpotifyConnection.errorCodes(error))); polling while connected") }
        })
        connected?()
    }
    func appRemote(_ appRemote: SPTAppRemote, didFailConnectionAttemptWithError error: Error?) { if active { failed?(error) } }
    func appRemote(_ appRemote: SPTAppRemote, didDisconnectWithError error: Error?) { if active { failed?(error) } }
    func playerStateDidChange(_ playerState: SPTAppRemotePlayerState) { receive(playerState) }
}
#endif
