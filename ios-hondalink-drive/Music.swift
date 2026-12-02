// SPDX-License-Identifier: GPL-3.0-only
import UIKit
import MediaPlayer

final class MusicModel {
    enum Source { case none, appleMusic, spotify }
    let spotify: SpotifyConnection?
    init(spotify: Bool = false, connection: SpotifyConnection? = nil) {
        self.spotify = spotify ? (connection ?? SpotifyConnection()) : nil
        self.spotify?.changed = { [weak self] in self?.readSpotify() }
        if spotify { readSpotify() }
    }
    var canNext: Bool { spotify?.playback?.canNext ?? canControl }
    var canPrevious: Bool { spotify?.playback?.canPrevious ?? canControl }
    private func readSpotify() {
        guard let spotify else { return }
        clear(); status = spotify.status
        if let state = spotify.playback {
            source = .spotify; title = state.title; artist = state.artist; album = state.album
            duration = state.duration; elapsedAtRead = state.elapsed; readAt = Date()
            artwork = state.artwork; playing = state.playing; playbackStateKnown = true
        }
        changed?()
    }
    private lazy var player = MPMusicPlayerController.systemMusicPlayer
    private var timer: Timer?
    private var elapsedAtRead: Double = 0
    private var readAt = Date()
    private(set) var source = Source.none
    private(set) var title = ""
    private(set) var artist = ""
    private(set) var album = ""
    private(set) var artwork: UIImage?
    private(set) var playing = false
    private(set) var playbackStateKnown = false
    private(set) var duration: Double = 0
    private(set) var status = "Checking Apple Music…"
    private(set) var commandStatus = ""
    var changed: (() -> Void)?
    var log: ((String) -> Void)?
    var canControl: Bool { source != .none }
    var elapsed: Double {
        let result = elapsedAtRead + (playing ? Date().timeIntervalSince(readAt) : 0)
        return duration > 0 ? min(duration, max(0, result)) : max(0, result)
    }

    func start() {
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in self?.refresh() }
        refresh()
    }

    func authorizeAppleMusic() {
        MPMediaLibrary.requestAuthorization { [weak self] _ in
            DispatchQueue.main.async { self?.refresh() }
        }
    }

    func refresh() {
        if let spotify { spotify.refresh(); return }
        readAppleMusic()
    }

    private func readAppleMusic() {
        guard MPMediaLibrary.authorizationStatus() == .authorized else {
            clear()
            status = "Allow Apple Music access in Connection."
            changed?(); return
        }
        // Only inspect Apple's player with explicit library permission. This is
        // NOT presented as Spotify metadata or as a cross-app public API.
        guard let item = player.nowPlayingItem else {
            clear(); status = "No Apple Music item is selected."; changed?(); return
        }
        source = .appleMusic; title = item.title ?? "Apple Music"
        artist = item.artist ?? ""; album = item.albumTitle ?? ""
        artwork = item.artwork?.image(at: CGSize(width: 480, height: 480))
        playing = player.playbackState == .playing
        playbackStateKnown = true
        duration = item.playbackDuration
        elapsedAtRead = max(0, player.currentPlaybackTime); readAt = Date()
        status = "Apple Music connected"
        changed?()
    }

    private func clear() {
        source = .none; title = ""; artist = ""
        album = ""; artwork = nil; playing = false; playbackStateKnown = false
        duration = 0; elapsedAtRead = 0; readAt = Date()
    }

    #if DRIVE_RENDER
    func fixturePlaying(_ value: Bool, title: String = "") {
        clear(); playing = value; playbackStateKnown = true
        source = title.isEmpty ? .none : spotify == nil ? .appleMusic : .spotify
        self.title = title; changed?()
    }
    #endif
    func toggle() { send(2) }
    func previous() { send(5) }
    func next() { send(4) }
    private func send(_ command: Int32) {
        guard canControl else { return }
        switch source {
        case .appleMusic:
            if command == 2 { playing ? player.pause() : player.play() }
            else if command == 4 { player.skipToNextItem() }
            else if command == 5 { player.skipToPreviousItem() }
        case .spotify: spotify?.command(command)
        case .none: return
        }
        // Never report a successful transition until the player reports it.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in self?.refresh() }
    }
}
