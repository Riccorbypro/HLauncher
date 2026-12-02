// SPDX-License-Identifier: GPL-3.0-only
// Mac Catalyst harness: renders the real UIKit views and drives their real buttons.
import UIKit
import MapKit
import CoreLocation

@main
final class RenderDelegate: UIResponder, UIApplicationDelegate {
    lazy var model = DriveModel()
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        UserDefaults.standard.removeObject(forKey: "recentPlaces")
        UserDefaults.standard.removeObject(forKey: "favoritePlaces")
        UserDefaults.standard.removeObject(forKey: "lastDrivePage")
        return true
    }
}

@objc(RenderSceneDelegate)
final class RenderSceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var host: CanvasHost!
    private var model: DriveModel { (UIApplication.shared.delegate as! RenderDelegate).model }
    private var output: URL { URL(fileURLWithPath: ProcessInfo.processInfo.arguments.last!, isDirectory: true) }
    private var checks = 0
    private var searchPresenter: ParkedSearchPresenter?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        scene.sizeRestrictions?.minimumSize = CGSize(width:720,height:480)
        scene.sizeRestrictions?.maximumSize = CGSize(width:720,height:480)
        host = CanvasHost(model:model,external:false)
        let controller = UIViewController(); controller.view = host
        let window = UIWindow(windowScene:scene); window.rootViewController = controller
        window.overrideUserInterfaceStyle = .dark; self.window = window; window.makeKeyAndVisible()
        searchPresenter = ParkedSearchPresenter(model:model,root:controller)
        DispatchQueue.main.asyncAfter(deadline:.now()+2) { self.run() }
    }
    private func check(_ value: Bool,_ message: String) {
        checks += 1
        if !value { fatalError("UI FAIL: \(message)") }
        print("UI PASS: \(message)")
    }
    private func point(_ x: CGFloat,_ y: CGFloat) -> CGPoint {
        let fitted = CanvasGeometry.fitted(in:host.bounds)
        return CGPoint(x:(fitted.minX+x*fitted.width/720)/host.bounds.width,
                       y:(fitted.minY+y*fitted.height/480)/host.bounds.height)
    }
    private func tap(_ x: CGFloat,_ y: CGFloat) {
        let p = point(x,y); host.consume([.began(p),.ended(p,.zero)])
    }
    private func snapshot(_ name:String) {
        host.layoutIfNeeded(); host.canvas.layoutIfNeeded()
        let renderer = UIGraphicsImageRenderer(size:CanvasGeometry.size)
        let png = renderer.pngData { context in
            if name == "transition-open", let layer = host.canvas.layer.presentation() {
                layer.render(in:context.cgContext)
            } else {
                host.canvas.drawHierarchy(in:CGRect(origin:.zero,size:CanvasGeometry.size),afterScreenUpdates:true)
            }
        }
        try! png.write(to:output.appendingPathComponent(name+".png"))
    }
    private func descendants(_ view:UIView) -> [UIView] { view.subviews.flatMap { [$0] + descendants($0) } }
    private func run() {
        verifySpotifyConnection(check)
        let radioFixture = RadioSession()
        var deliveredTouches = 0, touchRefreshes = 0
        radioFixture.onTouch = { _ in deliveredTouches += 1 }
        radioFixture.onChange = { touchRefreshes += 1 }
        let down = HondaTouch([0,0,1,1,1,0,10,0,20,0,0,0,0,0])!
        let move = HondaTouch([0,0,2,1,2,0,20,0,20,0,0,0,0,0])!
        radioFixture.touchFixture(down)
        for _ in 0..<100 { radioFixture.touchFixture(move) }
        check(deliveredTouches == 101 && radioFixture.frames == 101, "all radio contacts reach input immediately without dropping frames")
        check(touchRefreshes == 0, "101 radio contacts do not trigger full UI or phone-table refreshes")
        check(!model.displayLab.registrationEnabled && !model.displayLab.retentionEnabled, "display experiments default off")
        model.displayLab.toggleRetention()
        check(model.displayLab.retentionEnabled && !model.displayLab.retainOnDisconnect(nil), "retention test does not fabricate an external window")
        model.displayLab.toggleRetention()
        check(!model.displayLab.retentionEnabled, "retention test can be disabled")
        UIView.setAnimationsEnabled(false)
        snapshot("apps")
        check(SpotifyConnection.validClientID(String(repeating: "a", count: 32)), "Spotify accepts a public Client ID")
        check(!SpotifyConnection.validClientID("secret") && !SpotifyConnection.validClientID(String(repeating: "a", count: 64)), "Spotify rejects malformed IDs and Client Secrets")
        check(SpotifyConnection.acceptsCallback(URL(string: SpotifyConnection.redirect + "#access_token=test")!), "Spotify accepts its registered callback")
        check(!SpotifyConnection.acceptsCallback(URL(string: "hondalinkdrive://elsewhere")!) && !SpotifyConnection.acceptsCallback(URL(string: SpotifyConnection.redirect + "/extra")!), "Spotify rejects unrelated callback destinations")
        check(!model.spotifyMusic.spotify!.handle(URL(string: "com.honda.hondalink.connect://")!), "Spotify leaves HondaLink URLs alone")
        let dots = descendants(host.canvas).compactMap { $0 as? UIButton }.filter { $0.accessibilityLabel == "Change home page" }
        check(dots.allSatisfy { $0.isHidden }, "one app drawer page has no dots, excluding dashboard")
        tap(460,90); check(model.page == .spotify, "Spotify has its own drawer app")
        snapshot("spotify")
        model.open(.apps); tap(312,90); check(model.page == .music, "Apple Music has its own drawer app")
        model.spotifyMusic.fixturePlaying(true, title: "Spotify fixture")
        model.appleMusic.fixturePlaying(false)
        model.open(.apps); tap(608,90)
        check(model.page == .spotify && model.music === model.spotifyMusic, "merged Now Playing opens active Spotify")
        model.spotifyMusic.fixturePlaying(false)
        model.appleMusic.fixturePlaying(true, title: "Apple Music fixture")
        model.open(.apps); tap(608,90)
        check(model.page == .music && model.music === model.appleMusic, "merged Now Playing switches to active Apple Music")
        model.open(.spotify)
        check(model.music === model.spotifyMusic && model.music.title.isEmpty, "Spotify page cannot display an Apple Music track")
        model.open(.dashboard)
        check(model.music === model.appleMusic, "dashboard follows active playback rather than last opened app")
        model.appleMusic.fixturePlaying(false); model.open(.music); model.open(.apps)
        tap(164,90); check(model.page == .maps,"radio-coordinate tap opens Maps")
        tap(38,429); check(model.page == .apps,"dock Home returns to apps")
        let a=point(420,350),b=point(680,350)
        host.consume([.began(a),.moved(CGPoint(x:0.2,y:0),b),.ended(b,CGPoint(x:0.2,y:0))])
        check(model.page == .dashboard,"right swipe opens dashboard")
        snapshot("dashboard")
        tap(38,239); check(model.page == .music,"dock opens Music")
        snapshot("music")
        let musicCards = descendants(host.canvas).compactMap { $0 as? MusicCard }
        check(musicCards.count == 2 && musicCards.allSatisfy { card in
            descendants(card).compactMap { $0 as? UILabel }.allSatisfy { ($0.text ?? "").isEmpty }
        },"both empty music cards contain no placeholder or status text")
        check(musicCards.allSatisfy { card in descendants(card).compactMap { $0 as? UIButton }.allSatisfy { !$0.isEnabled } },"blank playback cards retain disabled controls without claiming a playing item")
        let musicPoint=point(38,170)
        host.consume([.began(musicPoint),.cancelled,.ended(musicPoint,.zero)])
        check(model.page == .music,"disconnect cancellation cannot activate a dock press")
        model.page = .apps;host.layoutIfNeeded();host.canvas.layoutIfNeeded()
        let oldHome=point(312,90)
        host.consume([.began(oldHome)])
        model.page = .maps
        host.consume([.ended(oldHome,.zero)])
        check(model.page == .maps,"view changes cannot activate a stale held control")
        tap(38,170); check(model.page == .maps,"Maps dock target")
        let old = host.canvas.map.region.span.latitudeDelta
        host.consume([.pinch(1.5,point(380,230))])
        check(host.canvas.map.region.span.latitudeDelta < old,"radio pinch zooms the real MKMapView")
        let centerBefore = host.canvas.map.centerCoordinate.longitude
        let panStart=point(500,230),panEnd=point(400,230)
        host.consume([.began(panStart),.moved(CGPoint(x:-0.1,y:0),panEnd),.ended(panEnd,CGPoint(x:-0.1,y:0))])
        check(model.page == .maps && abs(host.canvas.map.centerCoordinate.longitude-centerBefore)>0.00001,"full Maps pan remains a map gesture, not a page swipe")
        tap(126,50); check(model.destinationsVisible,"radio opens destination list")
        snapshot("destinations")
        tap(126,50); check(!model.destinationsVisible,"radio closes destination list")
        DispatchQueue.main.asyncAfter(deadline:.now()+3) {
            self.snapshot("maps")
            self.routeTest()
        }
    }
    private func routeTest() {
        // Explicit test fixture, confined to this separate preview executable.
        let nav = model.navigation
        let fix = CLLocation(coordinate:CLLocationCoordinate2D(latitude:37.3317,longitude:-122.0307),
            altitude:0,horizontalAccuracy:5,verticalAccuracy:5,timestamp:Date())
        nav.locationManager(CLLocationManager(),didUpdateLocations:[fix])
        let destination=MKMapItem(location:CLLocation(latitude:37.3229,longitude:-122.0322),address:nil)
        destination.name="Cupertino Library"
        nav.choose(destination)
        let deadline=Date().addingTimeInterval(25)
        Timer.scheduledTimer(withTimeInterval:0.5,repeats:true) { timer in
            guard nav.route != nil || !nav.loadingRoute || Date()>deadline else { return }
            timer.invalidate()
            let unavailable="Route service unavailable during test: \(nav.status)"
            if let route=nav.route {
                self.check(route.distance>0,"live MapKit driving route from fixture coordinates")
                let fresh=CLLocation(coordinate:fix.coordinate,altitude:0,horizontalAccuracy:5,verticalAccuracy:5,timestamp:Date())
                nav.locationManager(CLLocationManager(),didUpdateLocations:[fresh])
                nav.begin();self.check(nav.navigating,"Go starts route with a recent GPS fix")
                self.check(nav.backgroundUpdatesEnabled,"active navigation requests legitimate background location delivery")
                let pageBeforeBackground = self.model.page
                self.model.phoneDidEnterBackground()
                self.check(nav.navigating && nav.route === route && self.model.page == pageBeforeBackground,"phone background lifecycle retains the route and current display page")
                self.model.phoneDidBecomeActive()
                self.check(nav.route === route && nav.backgroundUpdatesEnabled,"returning to the phone does not restart navigation")
                DispatchQueue.main.asyncAfter(deadline:.now()+3) {
                    self.check(self.host.canvas.map.region.span.latitudeDelta < 0.2,"route camera fits the local driving route")
                    self.snapshot("navigation")
                    let end = route.polyline.points()[route.polyline.pointCount-1].coordinate
                    let arrival = CLLocation(coordinate:end,altitude:0,horizontalAccuracy:5,verticalAccuracy:5,timestamp:Date())
                    nav.locationManager(CLLocationManager(),didUpdateLocations:[arrival])
                    self.check(nav.progress>0,"GPS progress advances along Apple's route")
                    self.check(nav.arrived && !nav.navigating,"route endpoint reports arrival")
                    self.check(!nav.backgroundUpdatesEnabled,"arrival stops background navigation delivery")
                    nav.end();self.check(nav.route == nil && !nav.navigating,"End clears route and navigation")
                    self.finish("Live Apple MapKit directions passed using explicit Cupertino GPS fixture; actual iPhone GPS not tested.")
                }
                return
            }
            self.finish(unavailable)
        }
    }
    private func finish(_ routing:String) {
        UIView.setAnimationsEnabled(false); model.open(.apps)
        host.layoutIfNeeded();host.canvas.layoutIfNeeded()
        UIView.setAnimationsEnabled(true)
        let snapshotsBefore = host.canvas.transitionSnapshotCount
        tap(312,90)
        check(host.canvas.transitionSnapshotCount == snapshotsBefore, "app launch animates live surfaces without full-page snapshots")
        check(model.page == .music && host.canvas.isAnimating,"app launch uses an in-flight UIKit transition")
        DispatchQueue.main.asyncAfter(deadline:.now()+0.12) {
            self.check((self.host.canvas.presentedIncomingScale ?? 1) < 0.99,"app launch is visually interpolating, not merely delaying a hard cut")
            self.snapshot("transition-open")
            DispatchQueue.main.asyncAfter(deadline:.now()+0.45) {
                self.check(self.host.canvas.motionPhase == "idle","app launch settles and removes transition overlay")
                self.model.open(.apps)
                self.check(self.host.canvas.isAnimating,"return to drawer animates")
                DispatchQueue.main.asyncAfter(deadline:.now()+0.45) { self.dragTests(routing) }
            }
        }
    }
    private func dragTests(_ routing:String) {
        let a=point(420,350),b=point(520,350)
        let snapshotsBefore = host.canvas.transitionSnapshotCount
        host.consume([.began(a),.moved(CGPoint(x:0.1,y:0),b)])
        check(host.canvas.transitionSnapshotCount == snapshotsBefore, "finger-following home drag does not rasterize either page")
        let refreshes = host.canvas.contentRefreshCount
        for _ in 0..<100 { model.notify() }
        check(host.canvas.contentRefreshCount == refreshes, "100 telemetry notifications do not rebuild the hierarchy during a drag")
        print("Motion preparation: \(String(format: "%.2f", host.canvas.lastPreparationMS)) ms on Catalyst; not an iPhone FPS measurement")
        check(host.canvas.motionPhase == "dragging" && abs(host.canvas.dragOffset-100)<1,"radio drag follows finger before changing the selected page")
        check(model.page == .apps,"partial page drag does not commit early")
        snapshot("page-drag")
        if let frames = host.canvas.motionFrames {
            check(abs(frames.outgoing.minX-100)<1 && abs(frames.incoming.minX+520)<1, "layout preserves both live surfaces at the actual finger-following positions")
        } else { check(false, "drag retains both live surfaces") }
        host.consume([.cancelled])
        DispatchQueue.main.asyncAfter(deadline:.now()+0.4) {
            self.check(self.model.page == .apps && self.host.canvas.motionPhase == "idle","cancelled drag springs back without a page change")
            let end=self.point(680,350)
            self.host.consume([.began(a),.moved(CGPoint(x:0.3,y:0),end),.ended(end,CGPoint(x:0.3,y:0))])
            self.check(self.model.page == .dashboard && self.host.canvas.isAnimating,"long drag commits and animates its remaining distance")
            DispatchQueue.main.asyncAfter(deadline:.now()+0.45) {
                self.check(self.host.canvas.motionPhase == "idle","page transition finishes cleanly")
                self.snapshot("dashboard")
                self.model.open(.music)
                self.tap(38,170)
                self.check(self.model.page == .maps, "a dock tap interrupts an app transition immediately")
                DispatchQueue.main.asyncAfter(deadline:.now()+0.45) {
                    self.check(self.host.canvas.motionPhase == "idle", "interrupted transitions restore the live views cleanly")
                    self.keyboardTests(routing)
                }
            }
        }
    }
    private func keyboardTests(_ routing:String) {
        model.radio.parkingFixture(nil);model.requestDestinationSearch()
        check(model.searchRequest == nil && model.phoneInputRequired && searchPresenter?.alert == nil,"unknown parking requires deliberate phone input")
        model.radio.parkingFixture(16);model.requestDestinationSearch()
        check(searchPresenter?.alert?.textFields?.count == 1,"fresh parked signal opens a native UIKit search text field")
        DispatchQueue.main.asyncAfter(deadline:.now()+0.4) {
            self.check(self.searchPresenter?.alert?.textFields?.first?.isFirstResponder == true,"parked search activates the native input responder")
            self.searchPresenter?.alert?.textFields?.first?.text = "Preserved draft"
            self.model.radio.parkingFixture(0)
            self.check(self.searchPresenter?.alert == nil && self.model.searchDraft == "Preserved draft","brake release dismisses the popup and retains the draft")
            self.model.radio.parkingFixture(16,age:6);self.model.requestDestinationSearch()
            self.check(self.model.searchRequest == nil && self.searchPresenter?.alert == nil,"stale parking cannot open or queue the keyboard")
            self.check(!self.model.submitParkedSearch("Blocked search"),"submission rechecks parking instead of trusting the original popup")
            self.model.radio.clearParkingFixture()
            UIView.setAnimationsEnabled(false);self.model.open(.apps)
            self.snapshot("apps")
            self.finishReport(routing)
        }
    }
    private func finishReport(_ routing:String) {
        let report="PASS: \(checks) real UIKit motion, parking/keyboard and navigation interaction checks.\n\(routing)\nParking and music-provider selection used explicit test-only fixtures. No physical vehicle connection or real Spotify authorization/playback was tested.\n"
        try! report.write(to:output.appendingPathComponent("ui-tests.txt"),atomically:true,encoding:.utf8)
        print(report);fflush(stdout);exit(0)
    }
}

// Exercises the same callback/lifecycle code shipped on iPhone. Only SDK IO and
// token storage are replaced; no Spotify account credentials or device needed.
private final class TestSpotifyTokens: SpotifyTokenStorage {
    var value: String?
    func read() -> String? { value }
    func write(_ value: String?) -> Bool { self.value = value; return true }
}
private final class TestSpotifyTransport: SpotifyTransport {
    var connected: (() -> Void)?; var failed: ((Error?) -> Void)?
    var playback: ((SpotifyPlayback) -> Void)?; var issue: ((String) -> Void)?
    var connects = 0; var stopped = false; var reads = 0; var commands: [Int32] = []
    func authorize(_ completion: @escaping (Bool) -> Void) { completion(true) }
    func connect(token: String) { connects += 1 }
    func disconnect() { stopped = true }
    func refresh() { reads += 1 }
    func command(_ command: Int32) { commands.append(command) }
}
private func verifySpotifyConnection(_ check: (Bool, String) -> Void) {
    let suite = "dev.hlauncher.spotify-tests." + UUID().uuidString
    let defaults = UserDefaults(suiteName: suite)!
    defer { defaults.removePersistentDomain(forName: suite) }
    let storage = TestSpotifyTokens()
    var transports: [TestSpotifyTransport] = []
    let factory: (String) -> SpotifyTransport? = { _ in let result = TestSpotifyTransport(); transports.append(result); return result }
    let spotify = SpotifyConnection(defaults: defaults, storage: storage, factory: factory)
    let drive = DriveModel(spotifyConnection: spotify)
    drive.open(.spotify)
    let canvas = DriveCanvas(model: drive)
    var logs: [String] = []; spotify.log = { logs.append($0) }
    check(spotify.configure(String(repeating: "a", count: 32)), "Spotify saves the public Client ID")
    spotify.becameActive(); spotify.authorize(); spotify.enteredBackground()
    check(spotify.phase == .authorizing, "Spotify app switch preserves pending authorization")
    let callback = URL(string: SpotifyConnection.redirect + "#access_token=test-only-token")!
    check(spotify.handle(callback) && spotify.phase == .authorized && spotify.linked, "Spotify callback accepts the token before scene activation")
    check(transports.count == 1, "Spotify defers live connection until the phone scene becomes active")
    spotify.becameActive()
    check(spotify.phase == .connecting && transports.last!.connects == 1, "scene activation starts exactly one live Spotify connection")
    spotify.becameActive()
    check(transports.count == 2, "duplicate activation does not start another connection attempt")
    let live = transports.last!; let stalePlayback = live.playback
    live.connected?()
    check(spotify.phase == .connected && spotify.actionTitle == "Spotify connected" && live.reads > 0, "successful SDK connection updates setup label and requests metadata")
    live.playback?(SpotifyPlayback(title: "Fixture", artist: "Artist", album: "Album", duration: 180, elapsed: 20, playing: true, canNext: true, canPrevious: false, artwork: nil))
    check(spotify.playback?.title == "Fixture" && spotify.playback?.playing == true, "SDK playback reaches the production Spotify connection model")
    check(drive.spotifyMusic.title == "Fixture" && drive.spotifyMusic.playing, "live Spotify state flows into the actual Drive music model")
    func labels(_ view: UIView) -> [UILabel] { view.subviews.flatMap { ($0 as? UILabel).map { [$0] } ?? labels($0) } }
    check(labels(canvas).contains { $0.text == "Fixture" }, "live Spotify metadata redraws the actual HDMI playback card")
    check(drive.nowPlayingPage == .spotify, "live Spotify playback selects the merged Now Playing provider")
    check(spotify.handle(callback) && spotify.phase == .connected, "duplicate OAuth delivery cannot downgrade an established connection")
    spotify.command(2); check(live.commands == [2], "playback controls reach the connected Spotify transport")
    spotify.enteredBackground()
    stalePlayback?(SpotifyPlayback(title: "Old", artist: "", album: "", duration: 1, elapsed: 0, playing: true, canNext: true, canPrevious: true, artwork: nil))
    check(spotify.playback == nil && live.stopped && spotify.linked, "background disconnect preserves authorization and rejects stale playback")
    spotify.becameActive()
    transports.last!.failed?(NSError(domain: "SPTAppRemoteErrorDomain", code: -1001, userInfo: [NSLocalizedDescriptionKey: "do not log test-only-token"]))
    check(spotify.phase == .failed && spotify.lastFailure.contains("-1001") && spotify.actionTitle == "Reconnect Spotify", "live failure retains a useful error code and distinct reconnect state")
    check(!logs.joined().contains("test-only-token"), "Spotify diagnostics never log OAuth tokens or raw error descriptions")
    spotify.unlink()
    check(!spotify.linked && storage.value == nil, "unlink removes stored Spotify authorization")
    spotify.becameActive(); spotify.authorize()
    check(spotify.handle(URL(string: SpotifyConnection.redirect + "#error=unknown_error&error_description=secret")!) && spotify.status.contains("unknown_error"), "Spotify authorization errors are identified instead of being hidden as connection failures")
    spotify.authorize(); spotify.enteredBackground()
    let restored = SpotifyConnection(defaults: defaults, storage: storage, factory: factory)
    check(restored.handle(callback) && restored.linked, "a cold callback restores the recent authorization request after process recreation")
    restored.becameActive(); check(restored.phase == .connecting, "cold callback connects after foreground activation")
    restored.unlink()
    let unsolicited = SpotifyConnection(defaults: defaults, storage: storage, factory: factory)
    check(unsolicited.handle(callback) && !unsolicited.linked, "an unsolicited OAuth callback cannot link a Spotify account")
    spotify.unlink()
}
