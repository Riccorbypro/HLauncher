// SPDX-License-Identifier: GPL-3.0-only
import UIKit

enum DrivePage: String { case apps, dashboard, maps, music, spotify }
extension DrivePage { var isMusic: Bool { self == .music || self == .spotify }; var isHome: Bool { self == .apps || self == .dashboard } }

final class DriveModel {
    static let changed = Notification.Name("HondaLinkDriveChanged")
    let radio = RadioSession()
    let hdmi = HDMIController()
    lazy var displayLab = DisplayLab(model: self)
    let navigation = NavigationModel()
    let appleMusic = MusicModel()
    let spotifyMusic: MusicModel
    private(set) var selectedMusic: DrivePage = .music
    var nowPlayingPage: DrivePage {
        if spotifyMusic.playing { return .spotify }
        if appleMusic.playing { return .music }
        return selectedMusic
    }
    var nowPlayingMusic: MusicModel { nowPlayingPage == .spotify ? spotifyMusic : appleMusic }
    var music: MusicModel { (page.isMusic ? page : nowPlayingPage) == .spotify ? spotifyMusic : appleMusic }
    func openNowPlaying() { open(nowPlayingPage) }
    var page = DrivePage(rawValue: UserDefaults.standard.string(forKey: "lastDrivePage") ?? "") ?? .apps {
        didSet { if page.isMusic { selectedMusic = page }; if !previewMode { UserDefaults.standard.set(page.rawValue, forKey: "lastDrivePage") }; notify() }
    }
    private(set) var phoneInBackground = false
    var destinationsVisible = false { didSet { if oldValue != destinationsVisible { notify() } } }
    var destinationOffset = 0 { didSet { notify() } }
    private(set) var searchRequest: UUID?
    var searchDraft = ""
    private(set) var phoneInputRequired = false
    var parkedKeyboardAllowed: Bool {
        guard radio.parkingEvidence.permitsKeyboard(at: ProcessInfo.processInfo.systemUptime) else { return false }
        if let location = navigation.location, abs(location.timestamp.timeIntervalSinceNow) < 5,
           location.horizontalAccuracy >= 0, location.horizontalAccuracy < 50, location.speed >= 0.5 { return false }
        return true
    }
    func requestDestinationSearch() {
        destinationsVisible = true
        phoneInputRequired = !parkedKeyboardAllowed
        searchRequest = parkedKeyboardAllowed ? UUID() : nil
        notify()
    }
    func submitParkedSearch(_ query: String) -> Bool {
        guard parkedKeyboardAllowed else { phoneInputRequired = true; searchRequest = nil; notify(); return false }
        searchDraft = query; searchRequest = nil; phoneInputRequired = false
        destinationOffset = 0; navigation.find(query)
        return true
    }
    func dismissSearchRequest() { searchRequest = nil }
    func requirePhoneInput() { searchRequest = nil; phoneInputRequired = true; notify() }
    weak var externalCanvas: CanvasHost?
    private var input = RemoteInput()
    private var timer: Timer?
    let previewMode = ProcessInfo.processInfo.arguments.contains("--preview")

    init(spotifyConnection: SpotifyConnection? = nil) {
        spotifyMusic = MusicModel(spotify: true, connection: spotifyConnection)
        radio.onChange = { [weak self] in self?.notify() }
        radio.onTouch = { [weak self] touch in
            guard let self, self.hdmi.attached else { return }
            self.externalCanvas?.consume(self.input.feed(touch))
        }
        radio.onCancelTouch = { [weak self] in self?.cancelInput() }
        hdmi.onChange = { [weak self] in self?.cancelInput(); self?.notify() }
        hdmi.log = { [weak self] in self?.radio.addLog($0) }
        navigation.changed = { [weak self] in self?.notify() }
        navigation.selected = { [weak self] in self?.destinationsVisible = false; self?.page = .maps }
        for player in [appleMusic, spotifyMusic] {
            player.changed = { [weak self] in self?.notify() }
            player.log = { [weak self] in self?.radio.addLog($0) }
        }
        spotifyMusic.spotify?.log = { [weak self] in self?.radio.addLog($0) }
        if page.isMusic { selectedMusic = page }
    }

    func start() {
        if !previewMode { radio.start(); appleMusic.start(); spotifyMusic.start() }
        UIDevice.current.isBatteryMonitoringEnabled = true
        for notification in [UIDevice.batteryLevelDidChangeNotification, UIDevice.batteryStateDidChangeNotification] {
            NotificationCenter.default.addObserver(forName: notification, object: nil, queue: .main) { [weak self] _ in self?.notify() }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in self?.notify() }
    }

    func notify() {
        if searchRequest != nil && !parkedKeyboardAllowed { searchRequest = nil; phoneInputRequired = true }
        NotificationCenter.default.post(name: Self.changed, object: self)
    }
    @discardableResult func handleIncomingURL(_ url: URL, coldLaunch: Bool = false) -> Bool {
        if isHondaLaunchURL(url) {
            // Never log URL arguments: other schemes carry authorization tokens.
            radio.addLog("Honda app launch: \(url.scheme ?? "") · \(coldLaunch ? "new scene" : "existing scene")")
            if !previewMode { radio.scan(force: true) }
            return true
        }
        return spotifyMusic.spotify?.handle(url) ?? false
    }
    func cancelInput() { externalCanvas?.consume(input.cancel()) }
    func phoneDidEnterBackground() {
        phoneInBackground = true; cancelInput(); externalCanvas?.canvas.finishMotion(); spotifyMusic.spotify?.enteredBackground()
        radio.addLog("Phone scene backgrounded; retaining accessory sessions and external window")
    }
    func phoneDidBecomeActive() {
        phoneInBackground = false
        if !previewMode { radio.scan(); appleMusic.refresh(); spotifyMusic.spotify?.becameActive() }
        notify()
    }
    func open(_ page: DrivePage) { cancelInput(); dismissSearchRequest(); destinationsVisible = false; self.page = page }
    func toggleHome() { open(page == .apps ? .dashboard : .apps) }
    func exportLog() -> String {
        "HondaLink Drive 0.4.0\niOS \(UIDevice.current.systemVersion)\n\(hdmi.status)\nUIKit display maximum: \(hdmi.maximumFPS) FPS; UI target: 60 FPS\n\(displayLab.summary)\nModes: \(hdmi.modes)\n\(appleMusic.status)\nSpotify: \(spotifyMusic.spotify?.status ?? "unavailable")\nSpotify failure: \(spotifyMusic.spotify?.lastFailure ?? "")\n\(navigation.locationPermission)\n\(radio.vehicleText)\n\n" + radio.log.joined(separator: "\n")
    }
}
