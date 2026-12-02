// SPDX-License-Identifier: GPL-3.0-only
import UIKit
import MapKit

private let panelColor = UIColor(red: 0.11, green: 0.115, blue: 0.13, alpha: 1)
private let secondaryInk = UIColor(red: 0.70, green: 0.71, blue: 0.74, alpha: 1)

final class BatteryGlyph: UIView {
    private var level: Float = -1
    private var state = UIDevice.BatteryState.unknown
    func update(level: Float, state: UIDevice.BatteryState) {
        self.level = level; self.state = state
        accessibilityLabel = state == .charging ? "Charging" : state == .full ? "Fully charged, power connected" : level < 0 ? "Battery unavailable" : "On battery"
        isAccessibilityElement = true; setNeedsDisplay()
    }
    override func draw(_ rect: CGRect) {
        let body = CGRect(x: 1, y: 1, width: bounds.width-5, height: bounds.height-2)
        let charging = state == .charging || state == .full
        let color: UIColor = charging ? .systemGreen : level >= 0 && level <= 0.2 ? .systemRed : .white
        color.withAlphaComponent(0.8).setStroke()
        let outline = UIBezierPath(roundedRect: body, cornerRadius: 3); outline.lineWidth = 1.5; outline.stroke()
        color.withAlphaComponent(0.7).setFill()
        UIBezierPath(roundedRect: CGRect(x: body.maxX+1, y: bounds.midY-3, width: 2, height: 6), cornerRadius: 1).fill()
        if level >= 0 {
            let fill = body.insetBy(dx: 2, dy: 2)
            UIBezierPath(roundedRect: CGRect(x: fill.minX, y: fill.minY, width: fill.width*CGFloat(min(1,max(0,level))), height: fill.height), cornerRadius: 1).fill()
        } else {
            UIBezierPath(rect: CGRect(x: body.midX-4, y: body.midY-0.7, width: 8, height: 1.4)).fill()
        }
        if charging {
            let bolt = UIImage(systemName: "bolt.fill")?.withTintColor(.white, renderingMode: .alwaysOriginal)
            bolt?.draw(in: CGRect(x: body.midX-5, y: -1, width: 10, height: bounds.height+2))
        }
    }
}

func driveLabel(_ size: CGFloat, weight: UIFont.Weight = .regular, color: UIColor = .white) -> UILabel {
    let label = UILabel(); label.font = .systemFont(ofSize: size, weight: weight)
    label.textColor = color; label.numberOfLines = 1
    return label
}

func driveButton(_ symbol: String, size: CGFloat = 26, action: @escaping () -> Void) -> UIButton {
    let button = UIButton(type: .system)
    button.setImage(UIImage(systemName: symbol, withConfiguration: UIImage.SymbolConfiguration(pointSize: size, weight: .medium)), for: .normal)
    button.tintColor = .white; button.addAction(UIAction { _ in action() }, for: .touchUpInside)
    button.layer.cornerRadius = 14
    button.accessibilityLabel = symbol
    return button
}

final class AppIcon: UIView {
    enum Kind { case maps, music, spotify, nowPlaying }
    let kind: Kind
    init(_ kind: Kind) { self.kind = kind; super.init(frame: .zero); isUserInteractionEnabled = false; isOpaque = false }
    required init?(coder: NSCoder) { nil }
    override func draw(_ rect: CGRect) {
        guard let context = UIGraphicsGetCurrentContext() else { return }
        let box = bounds.insetBy(dx: 1, dy: 1)
        context.saveGState(); UIBezierPath(roundedRect: box, cornerRadius: box.width * 0.23).addClip()
        if kind == .nowPlaying {
            UIColor(white: 0.25, alpha: 1).setFill(); context.fill(box)
            UIImage(systemName: "waveform", withConfiguration: UIImage.SymbolConfiguration(pointSize: box.width*0.55, weight: .medium))?.withTintColor(.white, renderingMode: .alwaysOriginal).draw(in: box.insetBy(dx: box.width*0.21, dy: box.height*0.21))
        } else if kind == .spotify {
            UIColor(red: 0.12, green: 0.84, blue: 0.38, alpha: 1).setFill(); context.fill(box)
            UIColor.black.setStroke()
            for index in 0..<3 {
                let y = box.height * (0.35 + Double(index)*0.15)
                let path = UIBezierPath(); path.move(to: CGPoint(x: box.width*0.23, y: y))
                path.addQuadCurve(to: CGPoint(x: box.width*0.78, y: y+box.height*0.07), controlPoint: CGPoint(x: box.width*0.5, y: y-box.height*0.12))
                path.lineWidth = box.width*0.055; path.lineCapStyle = .round; path.stroke()
            }
        } else if kind == .music {
            let colors = [UIColor(red: 1, green: 0.28, blue: 0.39, alpha: 1).cgColor,
                          UIColor(red: 0.91, green: 0.10, blue: 0.27, alpha: 1).cgColor] as CFArray
            context.drawLinearGradient(CGGradient(colorsSpace: CGColorSpaceCreateDeviceRGB(), colors: colors, locations: [0,1])!,
                start: .zero, end: CGPoint(x: 0, y: bounds.height), options: [])
            let image = UIImage(systemName: "music.note", withConfiguration: UIImage.SymbolConfiguration(pointSize: box.width * 0.59, weight: .medium))?.withTintColor(.white, renderingMode: .alwaysOriginal)
            image?.draw(in: CGRect(x: box.width * 0.22, y: box.height * 0.18, width: box.width * 0.60, height: box.height * 0.66))
        } else {
            UIColor(red: 0.88, green: 0.91, blue: 0.83, alpha: 1).setFill(); context.fill(box)
            UIColor(red: 0.60, green: 0.80, blue: 0.45, alpha: 1).setFill()
            context.fill(CGRect(x: 0, y: 0, width: bounds.width * 0.35, height: bounds.height))
            let river = UIBezierPath(); river.move(to: CGPoint(x: bounds.width * 0.84, y: -4))
            river.addCurve(to: CGPoint(x: bounds.width * 0.85, y: bounds.height + 4),
                controlPoint1: CGPoint(x: bounds.width * 0.52, y: bounds.height * 0.3),
                controlPoint2: CGPoint(x: bounds.width * 1.08, y: bounds.height * 0.6))
            UIColor(red: 0.40, green: 0.75, blue: 0.95, alpha: 1).setStroke(); river.lineWidth = box.width * 0.23; river.stroke()
            let road = UIBezierPath(); road.move(to: CGPoint(x: -5, y: box.height * 0.83)); road.addLine(to: CGPoint(x: box.width * 0.9, y: -5))
            UIColor.white.setStroke(); road.lineWidth = box.width * 0.24; road.stroke()
            UIColor.systemYellow.setStroke(); road.lineWidth = box.width * 0.09; road.stroke()
            let image = UIImage(systemName: "location.north.circle.fill")?.withTintColor(.systemBlue, renderingMode: .alwaysOriginal)
            image?.draw(in: CGRect(x: box.width * 0.31, y: box.height * 0.30, width: box.width * 0.42, height: box.height * 0.42))
        }
        context.restoreGState()
    }
}

final class WallpaperView: UIView {
    override func draw(_ rect: CGRect) {
        guard let context = UIGraphicsGetCurrentContext() else { return }
        context.setFillColor(UIColor(red: 0.065, green: 0.07, blue: 0.08, alpha: 1).cgColor)
        context.fill(bounds)
    }
}

final class MusicCard: UIView {
    private let model: DriveModel
    private let compact: Bool
    var providerPage: DrivePage?
    private var player: MusicModel {
        guard let providerPage else { return compact ? model.nowPlayingMusic : model.music }; return providerPage == .spotify ? model.spotifyMusic : model.appleMusic
    }
    private let art = UIImageView()
    private let placeholder = UIImageView(image: UIImage(systemName: "music.note"))
    private let titleLabel = driveLabel(25, weight: .semibold)
    private let artistLabel = driveLabel(19, color: secondaryInk)
    private let albumLabel = driveLabel(17, color: secondaryInk)
    private let sourceLabel = driveLabel(13, color: secondaryInk)
    private let elapsedLabel = driveLabel(13, color: secondaryInk)
    private let remainingLabel = driveLabel(13, color: secondaryInk)
    private let progress = UIProgressView(progressViewStyle: .default)
    private lazy var previous = driveButton("backward.fill", size: 30) { [weak self] in self?.player.previous() }
    private lazy var play = driveButton("play.fill", size: 40) { [weak self] in self?.player.toggle() }
    private lazy var nextTrack = driveButton("forward.fill", size: 30) { [weak self] in self?.player.next() }

    init(model: DriveModel, compact: Bool) {
        self.model = model; self.compact = compact
        super.init(frame: .zero)
        backgroundColor = panelColor; layer.cornerRadius = 20; clipsToBounds = true
        art.contentMode = .scaleAspectFill; art.clipsToBounds = true; art.layer.cornerRadius = 8
        art.backgroundColor = UIColor(white: 0.20, alpha: 1)
        placeholder.tintColor = UIColor(white: 0.55, alpha: 1); placeholder.contentMode = .scaleAspectFit
        titleLabel.numberOfLines = compact ? 2 : 2
        artistLabel.numberOfLines = compact ? 2 : 1
        sourceLabel.numberOfLines = 2
        progress.progressTintColor = .white; progress.trackTintColor = .white.withAlphaComponent(0.2)
        for view in [art, placeholder, titleLabel, artistLabel, albumLabel, sourceLabel, elapsedLabel, remainingLabel, progress, previous, play, nextTrack] { addSubview(view) }
        previous.accessibilityLabel = "Previous track"; nextTrack.accessibilityLabel = "Next track"; play.accessibilityLabel = "Play or pause"
    }
    required init?(coder: NSCoder) { nil }
    override func layoutSubviews() {
        super.layoutSubviews()
        let width = bounds.width
        if compact {
            art.frame = CGRect(x: 20, y: 20, width: 64, height: 64)
            placeholder.frame = art.frame.insetBy(dx: 15, dy: 15)
            titleLabel.frame = CGRect(x: 20, y: 104, width: width-40, height: 56)
            titleLabel.font = .systemFont(ofSize: 21, weight: .semibold)
            artistLabel.frame = CGRect(x: 20, y: 168, width: width-40, height: 48)
            artistLabel.font = .systemFont(ofSize: 16)
            previous.frame = CGRect(x: 8, y: bounds.height-76, width: 62, height: 62)
            play.frame = CGRect(x: width/2-32, y: bounds.height-76, width: 64, height: 62)
            nextTrack.frame = CGRect(x: width-70, y: bounds.height-76, width: 62, height: 62)
            sourceLabel.frame = CGRect(x: 94, y: 20, width: width-110, height: 56)
            albumLabel.isHidden = true; progress.isHidden = true
            elapsedLabel.isHidden = true; remainingLabel.isHidden = true
        } else {
            art.frame = CGRect(x: 28, y: 80, width: 228, height: 228)
            placeholder.frame = art.frame.insetBy(dx: 70, dy: 70)
            titleLabel.frame = CGRect(x: 280, y: 80, width: width-308, height: 72)
            artistLabel.frame = CGRect(x: 280, y: 160, width: width-308, height: 28)
            albumLabel.frame = CGRect(x: 280, y: 196, width: width-308, height: 24)
            progress.frame = CGRect(x: 280, y: 240, width: width-308, height: 4)
            elapsedLabel.frame = CGRect(x: 280, y: 250, width: 75, height: 20)
            remainingLabel.frame = CGRect(x: width-102, y: 250, width: 75, height: 20)
            remainingLabel.textAlignment = .right
            previous.frame = CGRect(x: 284, y: 292, width: 74, height: 68)
            play.frame = CGRect(x: 386, y: 284, width: 84, height: 84)
            nextTrack.frame = CGRect(x: 496, y: 292, width: 74, height: 68)
            sourceLabel.frame = CGRect(x: 28, y: 336, width: 225, height: 55)
        }
    }
    func refresh() {
        let music = player
        let empty = !music.canControl
        titleLabel.text = empty ? nil : music.title
        artistLabel.text = empty ? nil : music.artist; albumLabel.text = empty ? nil : music.album
        art.image = empty ? nil : music.artwork
        art.backgroundColor = empty ? .clear : UIColor(white: 0.20, alpha: 1)
        placeholder.isHidden = empty || music.artwork != nil
        sourceLabel.text = nil
        sourceLabel.isHidden = true
        progress.isHidden = compact || empty
        progress.progress = music.duration > 0 ? Float(music.elapsed / music.duration) : 0
        elapsedLabel.text = empty ? nil : Self.clock(music.elapsed)
        remainingLabel.text = empty ? nil : music.duration > 0 ? "−"+Self.clock(music.duration-music.elapsed) : "—"
        for button in [play, previous, nextTrack] { button.isEnabled = music.canControl; button.alpha = music.canControl ? 1 : 0.35 }
        previous.isEnabled = music.canPrevious; nextTrack.isEnabled = music.canNext
        play.setImage(UIImage(systemName: !music.playbackStateKnown && music.canControl ? "playpause.fill" : music.playing ? "pause.fill" : "play.fill",
            withConfiguration: UIImage.SymbolConfiguration(pointSize: compact ? 32 : 40, weight: .medium)), for: .normal)
    }
    private static func clock(_ value: Double) -> String {
        guard value.isFinite, value >= 0 else { return "0:00" }
        let seconds = Int(min(value, 360000)); return "\(seconds/60):\(String(format: "%02d", seconds%60))"
    }
}

final class DriveCanvas: UIView, MKMapViewDelegate {
    let model: DriveModel
    let map = MKMapView()
    private let wallpaper = WallpaperView()
    private let dock = UIVisualEffectView(effect: UIBlurEffect(style: .systemUltraThinMaterialDark))
    private let timeLabel = driveLabel(21, weight: .semibold)
    private let batteryLabel = driveLabel(11, color: secondaryInk)
    private let batteryGlyph = BatteryGlyph()
    private let content = UIView()
    private let appsSurface = UIView()
    private let dashboardSurface = UIView()
    private let mapsSurface = UIView()
    private let musicSurface = UIView()
    private var mapLayoutDashboard = false
    private let clockFormatter: DateFormatter = { let f = DateFormatter(); f.dateFormat = "h:mm"; return f }()
    private(set) var contentRefreshCount = 0
    private(set) var transitionSnapshotCount = 0
    private(set) var lastPreparationMS: Double = 0
    private let heading = driveLabel(25, weight: .semibold)
    private let mapPanel = UIView()
    private let routeCard = UIView()
    private let instruction = driveLabel(24, weight: .semibold)
    private let routeDetail = driveLabel(17, color: secondaryInk)
    private let waiting = UIView()
    private let waitingTitle = driveLabel(28, weight: .semibold)
    private let waitingDetail = driveLabel(18, color: secondaryInk)
    private let destinations = UIView()
    private let destinationTitle = driveLabel(22, weight: .semibold)
    private let destinationHint = driveLabel(15, color: secondaryInk)
    private var placeButtons: [UIButton] = []
    private var appButtons: [UIButton] = []
    private var observer: NSObjectProtocol?
    private var routeShown: MKRoute?
    private var lastLocationTimestamp = Date.distantPast
    private var follow = true
    private var wasNavigating = false
    private lazy var dashboardMapTap = UITapGestureRecognizer(target: self, action: #selector(openDashboardMap))
    private var visualPage = DrivePage.apps
    private var motionLayer: UIView?
    private var outgoing: UIView?
    private var incoming: UIView?
    private var animator: UIViewPropertyAnimator?
    private let frameSampler = DisplayLinkSampler()
    private var motionID = UUID()
    private var dragSource: DrivePage?
    private var dragTarget: DrivePage?
    private(set) var dragOffset: CGFloat = 0
    private(set) var motionPhase = "idle"
    var isAnimating: Bool { motionPhase == "settling" }
    var presentedIncomingScale: CGFloat? { incoming?.layer.presentation()?.affineTransform().a }
    var motionFrames: (outgoing: CGRect, incoming: CGRect)? {
        guard let outgoing, let incoming else { return nil }; return (outgoing.frame, incoming.frame)
    }
    private lazy var fullMusic = MusicCard(model: model, compact: false)
    private lazy var miniMusic = MusicCard(model: model, compact: true)
    private lazy var mapsDock = dockButton(.maps) { [weak self] in self?.model.open(.maps) }
    private lazy var musicDock = dockButton(.nowPlaying) { [weak self] in self?.model.openNowPlaying() }
    private lazy var home = driveButton("square.grid.2x2.fill", size: 29) { [weak self] in self?.model.toggleHome() }
    private lazy var search = driveButton("magnifyingglass", size: 23) { [weak self] in
        guard let self else { return }
        if self.model.destinationsVisible { self.model.destinationsVisible = false }
        else { self.model.requestDestinationSearch() }
    }
    private lazy var locate = driveButton("location.fill", size: 23) { [weak self] in self?.recenter() }
    private lazy var zoomIn = driveButton("plus", size: 24) { [weak self] in self?.zoom(1.5) }
    private lazy var zoomOut = driveButton("minus", size: 24) { [weak self] in self?.zoom(1/1.5) }
    private lazy var go = textButton("Go", color: .systemGreen) { [weak self] in self?.model.navigation.begin() }
    private lazy var end = textButton("End", color: .systemRed) { [weak self] in self?.model.navigation.end() }
    private lazy var previousPlaces = driveButton("chevron.up", size: 22) { [weak self] in
        guard let self else { return }; self.model.destinationOffset = max(0, self.model.destinationOffset-4)
    }
    private lazy var nextPlaces = driveButton("chevron.down", size: 22) { [weak self] in
        guard let self else { return }; self.model.destinationOffset += 4
    }
    private lazy var appsDot = dot { [weak self] in self?.model.open(.apps) }
    private lazy var dashboardDot = dot { [weak self] in self?.model.open(.dashboard) }
    var external = false

    init(model: DriveModel) {
        self.model = model; super.init(frame: CGRect(origin: .zero, size: CanvasGeometry.size))
        overrideUserInterfaceStyle = .dark; clipsToBounds = true
        addSubview(wallpaper); addSubview(dock); addSubview(content)
        for view in [timeLabel, batteryLabel, batteryGlyph, mapsDock, musicDock, home] { dock.contentView.addSubview(view) }
        for surface in [appsSurface, dashboardSurface, mapsSurface, musicSurface] { content.addSubview(surface) }
        mapsSurface.addSubview(mapPanel); mapPanel.addSubview(map)
        mapPanel.addGestureRecognizer(dashboardMapTap)
        map.delegate = self; map.showsUserLocation = true
        map.preferredConfiguration = MKStandardMapConfiguration(elevationStyle: .flat, emphasisStyle: .muted)
        map.overrideUserInterfaceStyle = .light; map.showsCompass = false
        map.layer.cornerRadius = 20; map.clipsToBounds = true
        mapPanel.layer.cornerRadius = 20; mapPanel.clipsToBounds = true
        for view in [heading, fullMusic] { musicSurface.addSubview(view) }
        dashboardSurface.addSubview(miniMusic)
        for view in [destinations, routeCard, search, locate, zoomIn, zoomOut] { mapsSurface.addSubview(view) }
        for view in [appsDot, dashboardDot] { appsSurface.addSubview(view) }
        content.addSubview(waiting)
        routeCard.backgroundColor = panelColor; routeCard.layer.cornerRadius = 12
        instruction.numberOfLines = 2; routeDetail.numberOfLines = 2
        for view in [instruction, routeDetail, go, end] { routeCard.addSubview(view) }
        destinations.backgroundColor = panelColor; destinations.layer.cornerRadius = 16
        for view in [destinationTitle, destinationHint, previousPlaces, nextPlaces] { destinations.addSubview(view) }
        waiting.backgroundColor = panelColor; waiting.layer.cornerRadius = 20
        waitingTitle.text = "HondaLink Drive"; waitingDetail.numberOfLines = 5
        for view in [waitingTitle, waitingDetail] { waiting.addSubview(view) }
        for (kind, title, page) in [(AppIcon.Kind.maps, "Maps", DrivePage.maps), (.music, "Apple Music", .music), (.spotify, "Spotify", .spotify), (.nowPlaying, "Now Playing", .dashboard)] {
            let button = UIButton(type: .custom)
            let icon = AppIcon(kind); icon.tag = 1; button.addSubview(icon)
            let label = driveLabel(23, weight: .medium); label.tag = 2; label.text = title
            label.textAlignment = .center; button.addSubview(label)
            button.accessibilityLabel = title
            button.addAction(UIAction { [weak self] _ in
                if kind == .nowPlaying { self?.model.openNowPlaying() } else { self?.model.open(page) }
            }, for: .touchUpInside)
            appsSurface.addSubview(button); appButtons.append(button)
        }
        search.backgroundColor = panelColor; locate.backgroundColor = panelColor
        zoomIn.backgroundColor = panelColor; zoomOut.backgroundColor = panelColor
        locate.accessibilityLabel = "Follow current location"; search.accessibilityLabel = "Destinations"
        zoomIn.accessibilityLabel = "Zoom in"; zoomOut.accessibilityLabel = "Zoom out"
        home.accessibilityLabel = "Apps or dashboard"
        observer = NotificationCenter.default.addObserver(forName: DriveModel.changed, object: model, queue: .main) { [weak self] _ in self?.refresh() }
        refresh()
    }
    required init?(coder: NSCoder) { nil }
    deinit { _ = frameSampler.stop(); if let observer { NotificationCenter.default.removeObserver(observer) } }

    override func layoutSubviews() {
        super.layoutSubviews(); wallpaper.frame = bounds
        dock.frame = CGRect(x: 0, y: 0, width: 76, height: 480)
        timeLabel.frame = CGRect(x: 3, y: 21, width: 70, height: 28); timeLabel.textAlignment = .center
        batteryLabel.frame = CGRect(x: 5, y: 53, width: 66, height: 16); batteryLabel.textAlignment = .center
        batteryGlyph.frame = CGRect(x: 24, y: 77, width: 29, height: 15)
        mapsDock.frame = CGRect(x: 15, y: 148, width: 46, height: 46)
        musicDock.frame = CGRect(x: 15, y: 215, width: 46, height: 46)
        home.frame = CGRect(x: 8, y: 405, width: 60, height: 59)
        content.frame = CGRect(x: 88, y: 0, width: 620, height: 480)
        for surface in [appsSurface, dashboardSurface, mapsSurface, musicSurface]
            where surface.superview === content || surface.superview === dashboardSurface {
            // Setting frame on a transformed surface would undo its finger-following
            // translation. The animation container owns those frames until settling.
            surface.frame = content.bounds
        }
        let dashboard = mapLayoutDashboard
        mapPanel.frame = dashboard ? CGRect(x: 0, y: 12, width: 400, height: 456) : CGRect(x: 0, y: 12, width: 620, height: 456)
        map.frame = mapPanel.bounds
        fullMusic.frame = CGRect(x: 0, y: 12, width: 620, height: 456)
        miniMusic.frame = CGRect(x: 410, y: 12, width: 210, height: 456)
        heading.frame = CGRect(x: 28, y: 24, width: 520, height: 40)
        for (index, button) in appButtons.enumerated() {
            button.frame = CGRect(x: 10+CGFloat(index)*148, y: 32, width: 132, height: 156)
            button.viewWithTag(1)?.frame = CGRect(x: 14, y: 0, width: 104, height: 104)
            button.viewWithTag(2)?.frame = CGRect(x: 0, y: 113, width: 132, height: 35)
        }
        appsDot.frame = CGRect(x: 312, y: 423, width: 42, height: 42)
        dashboardDot.frame = CGRect(x: 270, y: 423, width: 42, height: 42)
        search.frame = CGRect(x: 12, y: 24, width: 52, height: 52)
        let right: CGFloat = dashboard ? 336 : 556
        locate.frame = CGRect(x: right, y: 24, width: 52, height: 52)
        zoomIn.frame = CGRect(x: right, y: 90, width: 52, height: 52)
        zoomOut.frame = CGRect(x: right, y: 149, width: 52, height: 52)
        // Leave MapKit's attribution strip unobscured at the map's lower edge.
        routeCard.frame = dashboard ? CGRect(x: 10, y: 286, width: 380, height: 155) : CGRect(x: 10, y: 300, width: 600, height: 135)
        let cardWidth = routeCard.bounds.width
        instruction.frame = CGRect(x: 18, y: 12, width: cardWidth-116, height: 64)
        instruction.font = .systemFont(ofSize: dashboard ? 20 : 24, weight: .semibold)
        routeDetail.frame = CGRect(x: 18, y: 78, width: cardWidth-110, height: 45)
        go.frame = CGRect(x: cardWidth-90, y: 34, width: 76, height: 58); end.frame = go.frame
        destinations.frame = CGRect(x: 10, y: 82, width: dashboard ? 380 : 600, height: 353)
        destinationTitle.frame = CGRect(x: 18, y: 13, width: destinations.bounds.width-90, height: 30)
        destinationHint.frame = CGRect(x: 18, y: 48, width: destinations.bounds.width-36, height: 36)
        previousPlaces.frame = CGRect(x: destinations.bounds.width-56, y: 5, width: 44, height: 44)
        nextPlaces.frame = CGRect(x: destinations.bounds.width-56, y: 315, width: 44, height: 36)
        for (index, button) in placeButtons.enumerated() {
            button.frame = CGRect(x: 12, y: 90+CGFloat(index)*57, width: destinations.bounds.width-24, height: 53)
        }
        waiting.frame = CGRect(x: 16, y: 88, width: 588, height: 300)
        waitingTitle.frame = CGRect(x: 28, y: 28, width: 530, height: 45)
        waitingDetail.frame = CGRect(x: 28, y: 91, width: 530, height: 168)
    }

    func refresh() {
        let pageChanged = model.page != visualPage
        if pageChanged {
            if !UIView.areAnimationsEnabled || window == nil {
                finishMotion(); visualPage = model.page
            } else {
                transition(to: model.page)
                return
            }
        }
        // Radio/CAN/clock updates must not relayout the hierarchy under a drag.
        if motionLayer == nil {
            updateContents()
            // Touch may arrive before the next run-loop layout pass. Keep hit
            // testing consistent with the page the user has just opened.
            if pageChanged { layoutIfNeeded() }
        }
    }

    private func updateContents() {
        contentRefreshCount += 1
        timeLabel.text = clockFormatter.string(from: Date())
        let battery = UIDevice.current.batteryLevel
        batteryLabel.text = battery >= 0 ? "\(Int((min(1,battery)*100).rounded()))%" : "—"
        batteryLabel.accessibilityLabel = battery >= 0 ? "Battery \(batteryLabel.text ?? "")" : "Battery level unavailable"
        batteryGlyph.update(level: battery, state: UIDevice.current.batteryState)
        let apps = visualPage == .apps, dashboard = visualPage == .dashboard
        let maps = visualPage == .maps || dashboard
        if motionLayer == nil { arrangeSurfaces() }
        if maps { mapLayoutDashboard = dashboard }
        // Only app pages are represented. The current drawer has one page;
        // Dashboard is a separate home surface and never contributes a dot.
        appsDot.isHidden = true; dashboardDot.isHidden = true
        appsDot.alpha = 1; dashboardDot.alpha = 0.4
        mapPanel.isHidden = false; miniMusic.isHidden = false
        map.isScrollEnabled = visualPage == .maps
        map.isZoomEnabled = visualPage == .maps
        dashboardMapTap.isEnabled = dashboard
        fullMusic.isHidden = false; heading.isHidden = false
        if visualPage.isMusic { heading.text = visualPage == .spotify ? "Spotify" : "Apple Music" }
        if maps { for button in [search, locate, zoomIn, zoomOut] { button.isHidden = false } }
        if maps { for button in [locate, zoomIn, zoomOut] { button.isHidden = model.destinationsVisible } }
        mapsDock.alpha = maps ? 1 : 0.65; musicDock.alpha = visualPage.isMusic ? 1 : 0.65
        home.setImage(UIImage(systemName: apps ? "rectangle.split.2x1.fill" : "square.grid.2x2.fill",
            withConfiguration: UIImage.SymbolConfiguration(pointSize: 27, weight: .medium)), for: .normal)
        if visualPage.isMusic { fullMusic.providerPage = visualPage; fullMusic.refresh(); musicSurface.bringSubviewToFront(heading) }
        if dashboard { miniMusic.refresh() }
        content.bringSubviewToFront(waiting)
        let nav = model.navigation
        if maps {
        routeCard.isHidden = !maps || (nav.destination == nil && !dashboard) || model.destinationsVisible
        instruction.text = nav.arrived ? "You’ve arrived" : nav.destination == nil ? "Destinations" : nav.route == nil ? (nav.destination?.name ?? "Destination") : nav.nextInstruction
        let freshGPS = nav.location.map { abs($0.timestamp.timeIntervalSinceNow) < 20 } ?? false
        let routeStatus = nav.arrived ? "Destination" : nav.navigating ? (freshGPS ? "Estimated remaining" : "Waiting for GPS") : "Driving route"
        routeDetail.text = nav.route.map { _ in "\(durationText(nav.remainingTime)) · \(distanceText(nav.remainingDistance))\n\(routeStatus)" } ?? nav.status
        go.isHidden = nav.route == nil || nav.navigating || nav.arrived
        end.isHidden = nav.destination == nil || (!nav.navigating && !nav.arrived)
        end.setTitle(nav.arrived ? "Done" : "End", for: .normal)
        destinations.isHidden = !maps || !model.destinationsVisible
        if model.destinationsVisible { updateDestinations() }
        }
        waiting.isHidden = !external || model.radio.ready || model.previewMode
        waitingDetail.text = "Connect the iPhone to HandsFreeLink, select HondaLink on the radio, and keep this app open.\n\n\(model.radio.status)\n\(model.hdmi.status)"
        if let route = nav.route, route !== routeShown {
            routeShown = route; map.removeOverlays(map.overlays); map.addOverlay(route.polyline)
            map.removeAnnotations(map.annotations.filter { !($0 is MKUserLocation) })
            if let destination = nav.destination {
                let pin = MKPointAnnotation(); pin.coordinate = destination.location.coordinate; pin.title = destination.name
                map.addAnnotation(pin)
            }
            map.setVisibleMapRect(route.polyline.boundingMapRect, edgePadding: UIEdgeInsets(top: 95, left: 45, bottom: 165, right: 65), animated: false)
            follow = nav.navigating
        } else if nav.route == nil && routeShown != nil {
            routeShown = nil; map.removeOverlays(map.overlays)
            map.removeAnnotations(map.annotations.filter { !($0 is MKUserLocation) })
        }
        if nav.navigating && !wasNavigating {
            follow = true
            if let location = nav.location { center(location.coordinate) }
        }
        wasNavigating = nav.navigating
        if let location = nav.location, location.timestamp != lastLocationTimestamp {
            lastLocationTimestamp = location.timestamp
            if follow { center(location.coordinate) }
        }
        setNeedsLayout()
    }

    private func surface(for page: DrivePage) -> UIView {
        switch page {
        case .apps: return appsSurface
        case .dashboard: return dashboardSurface
        case .maps: return mapsSurface
        case .music, .spotify: return musicSurface
        }
    }
    private func arrangeSurfaces() {
        for surface in [appsSurface, dashboardSurface, mapsSurface, musicSurface] {
            if surface.superview !== content { content.addSubview(surface) }
            surface.transform = .identity; surface.alpha = 1
            surface.layer.cornerRadius = 0; surface.isHidden = true
        }
        if visualPage == .dashboard {
            dashboardSurface.insertSubview(mapsSurface, at: 0); mapsSurface.isHidden = false
        }
        surface(for: visualPage).isHidden = false
        content.bringSubviewToFront(waiting)
    }

    private func prepareMotion(from source: DrivePage, to target: DrivePage) {
        let started = ProcessInfo.processInfo.systemUptime
        finishMotion()
        let oldSurface = surface(for: source)
        // Only the shared MapKit/Music surface needs a snapshot when switching
        // between two presentations of that same view. Home drags use live views.
        let shared = (source == .maps && target == .dashboard) || (source == .dashboard && target == .maps) || (source.isMusic && target.isMusic)
        let old: UIView
        if shared, let snapshot = oldSurface.snapshotView(afterScreenUpdates: false) {
            old = snapshot; transitionSnapshotCount += 1
        } else if shared {
            // A first-frame fallback should not synchronously rasterize MapKit.
            old = UIView(frame: content.bounds); old.backgroundColor = panelColor
        } else { old = oldSurface }
        visualPage = target
        UIView.performWithoutAnimation { updateContents(); layoutIfNeeded() }
        let new = surface(for: target)
        let layer = UIView(frame: content.frame); layer.clipsToBounds = true; layer.isUserInteractionEnabled = false
        old.removeFromSuperview(); new.removeFromSuperview()
        old.frame = layer.bounds; new.frame = layer.bounds
        old.isHidden = false; new.isHidden = false
        layer.addSubview(old); layer.addSubview(new)
        addSubview(layer); motionLayer = layer
        outgoing = old; incoming = new
        visualPage = source
        content.isHidden = true
        lastPreparationMS = (ProcessInfo.processInfo.systemUptime-started)*1000
        frameSampler.start(screen: window?.screen)
    }

    private func animate(duration: TimeInterval, changes: @escaping () -> Void) {
        motionPhase = "settling"
        let id = UUID(); motionID = id
        guard UIView.areAnimationsEnabled, duration > 0 else { changes(); finishMotion(); return }
        animator = UIViewPropertyAnimator.runningPropertyAnimator(withDuration: duration, delay: 0,
            options: [.curveEaseOut, .allowUserInteraction, .preferredFramesPerSecond60], animations: changes) { [weak self] _ in
            guard let self, self.motionID == id else { return }
            self.finishMotion()
        }
    }

    private func transition(to target: DrivePage) {
        let source = visualPage
        prepareMotion(from: source, to: target)
        visualPage = target
        UIView.performWithoutAnimation { updateContents(); layoutIfNeeded() }
        guard let outgoing, let incoming else { finishMotion(); return }
        if UIAccessibility.isReduceMotionEnabled {
            incoming.alpha = 0
            animate(duration: 0.15) { incoming.alpha = 1; outgoing.alpha = 0 }
        } else if source.isHome && target.isHome {
            let direction: CGFloat = source == .apps ? -1 : 1
            incoming.transform = CGAffineTransform(translationX: direction*620, y: 0)
            animate(duration: 0.28) {
                outgoing.transform = CGAffineTransform(translationX: -direction*620, y: 0)
                incoming.transform = .identity
            }
        } else if source.isHome && !target.isHome {
            let x: CGFloat = source == .dashboard ? (target.isMusic ? 205 : -110) : (target == .spotify ? 62 : target == .music ? -86 : -234)
            let y: CGFloat = source == .dashboard ? 0 : -156
            let sx: CGFloat = source == .dashboard ? (target.isMusic ? 210/620 : 400/620) : 0.23
            incoming.transform = CGAffineTransform(translationX: x, y: y).scaledBy(x: sx, y: source == .dashboard ? 0.95 : 0.23)
            incoming.alpha = 0; incoming.layer.cornerRadius = 40; incoming.clipsToBounds = true
            animate(duration: 0.28) {
                incoming.transform = .identity; incoming.alpha = 1; incoming.layer.cornerRadius = 0
                outgoing.transform = CGAffineTransform(scaleX: 0.94, y: 0.94); outgoing.alpha = 0
            }
        } else if target.isHome {
            incoming.transform = CGAffineTransform(scaleX: 0.94, y: 0.94); incoming.alpha = 0
            animate(duration: 0.25) {
                incoming.transform = .identity; incoming.alpha = 1
                let x: CGFloat = target == .dashboard ? (source.isMusic ? 205 : -110) : (source == .spotify ? 62 : source == .music ? -86 : -234)
                let sx: CGFloat = target == .dashboard ? (source.isMusic ? 210/620 : 400/620) : 0.23
                outgoing.transform = CGAffineTransform(translationX: x, y: target == .dashboard ? 0 : -156).scaledBy(x: sx, y: target == .dashboard ? 0.95 : 0.23)
                outgoing.alpha = 0
            }
        } else {
            incoming.transform = CGAffineTransform(translationX: 60, y: 0); incoming.alpha = 0
            animate(duration: 0.25) {
                incoming.transform = .identity; incoming.alpha = 1
                outgoing.transform = CGAffineTransform(translationX: -40, y: 0); outgoing.alpha = 0
            }
        }
    }

    @discardableResult
    func beginPageDrag() -> Bool {
        guard model.page.isHome, !model.destinationsVisible, !isAnimating,
              waiting.isHidden else { return false }
        let source = model.page, target: DrivePage = source == .apps ? .dashboard : .apps
        prepareMotion(from: source, to: target)
        dragSource = source; dragTarget = target; dragOffset = 0; motionPhase = "dragging"
        incoming?.transform = CGAffineTransform(translationX: source == .apps ? -620 : 620, y: 0)
        return true
    }

    func updatePageDrag(_ translation: CGFloat) {
        guard let source = dragSource else { return }
        let allowed = source == .apps ? translation >= 0 : translation <= 0
        let offset = allowed ? min(620, max(-620, translation)) : translation*0.18
        dragOffset = offset
        outgoing?.transform = CGAffineTransform(translationX: offset, y: 0)
        incoming?.transform = CGAffineTransform(translationX: (source == .apps ? -620 : 620)+offset, y: 0)
    }

    func endPageDrag(velocity: CGFloat = 0, cancelled: Bool = false) {
        guard let source = dragSource, let target = dragTarget else { return }
        let direction: CGFloat = source == .apps ? 1 : -1
        let travel = dragOffset*direction
        let commit = !cancelled && (travel > 620*0.28 || (travel > 12 && velocity*direction > 450))
        dragSource = nil; dragTarget = nil
        if commit {
            visualPage = target
            model.open(target)
            UIView.performWithoutAnimation { updateContents(); layoutIfNeeded() }
        }
        let remaining = commit ? 1-min(1,travel/620) : min(1,abs(travel)/620)
        animate(duration: UIAccessibility.isReduceMotionEnabled ? 0.15 : max(0.14,0.28*remaining)) { [weak self] in
            self?.outgoing?.transform = CGAffineTransform(translationX: commit ? direction*620 : 0, y: 0)
            self?.incoming?.transform = CGAffineTransform(translationX: commit ? 0 : -direction*620, y: 0)
        }
    }

    func cancelPageDrag() { if dragSource != nil { endPageDrag(cancelled: true) } }

    func finishMotion() {
        if let cadence = frameSampler.stop() {
            model.radio.addLog(String(format: "Motion prep %.2f ms; ", lastPreparationMS) + cadence, publish: false)
        }
        motionID = UUID(); animator?.stopAnimation(true); animator = nil
        let oldLayer = motionLayer
        motionLayer = nil; outgoing = nil; incoming = nil
        arrangeSurfaces(); oldLayer?.removeFromSuperview()
        dragSource = nil; dragTarget = nil; dragOffset = 0; motionPhase = "idle"
        content.isHidden = false
        arrangeSurfaces()
    }

    private func updateDestinations() {
        let nav = model.navigation
        var items: [(String, MKMapItem)] = []
        if nav.results.isEmpty {
            for name in ["Home", "Work"] { if let place = nav.favorites[name] { items.append((name+" · "+place.name, place.item)) } }
            items += nav.recent.map { ($0.name, $0.item) }
        } else { items = nav.results.map { ($0.name ?? "Destination", $0) } }
        let offset = min(model.destinationOffset, max(0, items.count-1))
        let visible = Array(items.dropFirst(offset).prefix(4))
        let identity = visible.map { "\($0.0):\($0.1.location.coordinate.latitude):\($0.1.location.coordinate.longitude)" }.joined(separator: "|")
        if destinations.accessibilityIdentifier != identity {
            destinations.accessibilityIdentifier = identity
            placeButtons.forEach { $0.removeFromSuperview() }; placeButtons.removeAll()
            for (name, item) in visible {
                let button = textButton(name, color: .white.withAlphaComponent(0.09)) { [weak self] in self?.model.navigation.choose(item) }
                button.titleLabel?.font = .systemFont(ofSize: 19, weight: .medium)
                button.contentHorizontalAlignment = .left
                var configuration = UIButton.Configuration.plain()
                configuration.contentInsets = NSDirectionalEdgeInsets(top: 0, leading: 14, bottom: 0, trailing: 14)
                configuration.baseForegroundColor = .white
                button.configuration = configuration
                button.titleLabel?.lineBreakMode = .byTruncatingTail
                destinations.addSubview(button); placeButtons.append(button)
            }
        }
        destinationTitle.text = nav.results.isEmpty ? "Destinations" : "Search results"
        destinationHint.text = model.phoneInputRequired ? "Type in Destinations on your iPhone" : items.isEmpty ? "Choose a destination on your iPhone" : "Recent and saved places"
        previousPlaces.isEnabled = offset > 0; nextPlaces.isEnabled = offset+4 < items.count
    }

    func recenter() {
        follow = true
        if let location = model.navigation.location { center(location.coordinate) }
    }
    private func center(_ coordinate: CLLocationCoordinate2D) {
        map.setRegion(MKCoordinateRegion(center: coordinate, latitudinalMeters: 1600, longitudinalMeters: 1600), animated: false)
    }
    func pan(_ delta: CGPoint) {
        follow = false
        let a = map.convert(CGPoint(x: map.bounds.midX, y: map.bounds.midY), toCoordinateFrom: map)
        let b = map.convert(CGPoint(x: map.bounds.midX-delta.x, y: map.bounds.midY-delta.y), toCoordinateFrom: map)
        guard CLLocationCoordinate2DIsValid(b), CLLocationCoordinate2DIsValid(a) else { return }
        map.setCenter(b, animated: false)
    }
    func zoom(_ scale: CGFloat, anchor: CGPoint? = nil) {
        guard scale.isFinite, scale > 0 else { return }
        follow = false
        let old = map.region
        let span = MKCoordinateSpan(latitudeDelta: min(160, max(0.0003, old.span.latitudeDelta / Double(scale))),
                                    longitudeDelta: min(170, max(0.0003, old.span.longitudeDelta / Double(scale))))
        map.setRegion(MKCoordinateRegion(center: old.center, span: span), animated: false)
    }
    func mapView(_ mapView: MKMapView, rendererFor overlay: MKOverlay) -> MKOverlayRenderer {
        let renderer = MKPolylineRenderer(overlay: overlay)
        renderer.strokeColor = .systemBlue; renderer.lineWidth = 8
        renderer.lineCap = .round; renderer.lineJoin = .round
        return renderer
    }
    func isMapPoint(_ point: CGPoint) -> Bool {
        guard visualPage == .maps || visualPage == .dashboard,
              !mapPanel.isHidden, !model.destinationsVisible else { return false }
        let mapPoint = map.convert(point, from: self)
        return map.bounds.contains(mapPoint) && (routeCard.isHidden || !routeCard.frame.contains(content.convert(point, from: self)))
    }
    @objc private func openDashboardMap() { if model.page == .dashboard { model.open(.maps) } }
    func swipe(_ horizontal: CGFloat) {
        if model.page == .apps && horizontal > 0 { model.open(.dashboard) }
        else if model.page == .dashboard && horizontal < 0 { model.open(.apps) }
    }
    private func dockButton(_ kind: AppIcon.Kind, action: @escaping () -> Void) -> UIButton {
        let button = UIButton(type: .custom); let icon = AppIcon(kind)
        icon.frame = CGRect(x: 0, y: 0, width: 46, height: 46); button.addSubview(icon)
        button.addAction(UIAction { _ in action() }, for: .touchUpInside)
        button.accessibilityLabel = kind == .maps ? "Maps" : kind == .spotify ? "Spotify" : kind == .nowPlaying ? "Now Playing" : "Apple Music"
        return button
    }
    private func textButton(_ title: String, color: UIColor, action: @escaping () -> Void) -> UIButton {
        let button = UIButton(type: .system); button.setTitle(title, for: .normal)
        button.titleLabel?.font = .systemFont(ofSize: 22, weight: .semibold)
        button.tintColor = .white; button.backgroundColor = color; button.layer.cornerRadius = 14
        button.addAction(UIAction { _ in action() }, for: .touchUpInside); return button
    }
    private func dot(_ action: @escaping () -> Void) -> UIButton {
        let button = driveButton("circle.fill", size: 7, action: action)
        button.accessibilityLabel = "Change home page"; return button
    }
}

final class CanvasHost: UIView, UIGestureRecognizerDelegate {
    let canvas: DriveCanvas
    private weak var pressed: UIButton?
    private var start: CGPoint?
    private var last: CGPoint?
    private var mapDrag = false
    private var maxTravel: CGFloat = 0
    private var paging = false
    private var lastMoveAt: TimeInterval = 0
    private var velocity: CGFloat = 0

    init(model: DriveModel, external: Bool) {
        canvas = DriveCanvas(model: model); super.init(frame: .zero)
        backgroundColor = .black; clipsToBounds = true
        canvas.external = external; addSubview(canvas)
        let pan = UIPanGestureRecognizer(target: self, action: #selector(localPan(_:)))
        pan.maximumNumberOfTouches = 1; pan.delegate = self
        canvas.addGestureRecognizer(pan)
    }
    required init?(coder: NSCoder) { nil }
    override func layoutSubviews() {
        super.layoutSubviews()
        let frame = CanvasGeometry.fitted(in: bounds)
        canvas.bounds = CGRect(origin: .zero, size: CanvasGeometry.size)
        canvas.transform = CGAffineTransform(scaleX: frame.width/720, y: frame.height/480)
        canvas.center = CGPoint(x: bounds.midX, y: bounds.midY)
    }
    override func gestureRecognizerShouldBegin(_ gesture: UIGestureRecognizer) -> Bool {
        guard let pan = gesture as? UIPanGestureRecognizer else { return true }
        let speed = pan.velocity(in: canvas)
        return canvas.model.page.isHome && !canvas.model.destinationsVisible && !canvas.isAnimating
            && pan.location(in: canvas).x >= 88 && abs(speed.x) > abs(speed.y)*1.2
    }
    @objc private func localPan(_ gesture: UIPanGestureRecognizer) {
        switch gesture.state {
        case .began:
            paging = canvas.beginPageDrag()
            if paging { canvas.updatePageDrag(gesture.translation(in: canvas).x) }
        case .changed:
            if paging { canvas.updatePageDrag(gesture.translation(in: canvas).x) }
        case .ended:
            if paging { paging = false; canvas.endPageDrag(velocity: gesture.velocity(in: canvas).x) }
        case .cancelled, .failed:
            if paging { paging = false; canvas.cancelPageDrag() }
        default: break
        }
    }
    private func logical(_ point: CGPoint) -> CGPoint? {
        CanvasGeometry.logical(CGPoint(x: point.x*bounds.width, y: point.y*bounds.height), in: bounds)
    }
    func consume(_ gestures: [RemoteGesture]) {
        for gesture in gestures {
            switch gesture {
            case .began(let point):
                reset()
                guard let position = logical(point) else { continue }
                if canvas.isAnimating {
                    guard position.x < 76 else { continue }
                    canvas.finishMotion()
                }
                start = position; last = position
                lastMoveAt = ProcessInfo.processInfo.systemUptime; velocity = 0
                pressed = button(at: position); pressed?.isHighlighted = true
                mapDrag = canvas.model.page == .maps && pressed == nil && canvas.isMapPoint(position)
            case .moved(_, let point):
                guard let position = logical(point) else { reset(); continue }
                guard let start, let last else { continue }
                maxTravel = max(maxTravel, hypot(position.x-start.x, position.y-start.y))
                if maxTravel > 12 { pressed?.isHighlighted = false }
                let dx = position.x-start.x, dy = position.y-start.y
                let now = ProcessInfo.processInfo.systemUptime
                if now-lastMoveAt > 0.001 { velocity = (position.x-last.x)/(now-lastMoveAt) }
                lastMoveAt = now
                if !paging, !mapDrag, start.x >= 88, abs(dx) > 8, abs(dx) > abs(dy)*1.2 {
                    paging = canvas.beginPageDrag()
                }
                if paging { canvas.updatePageDrag(dx) }
                else if mapDrag && maxTravel > 5 { canvas.pan(CGPoint(x: position.x-last.x, y: position.y-last.y)) }
                self.last = position
            case .ended(let point, _):
                defer { reset() }
                guard let position = logical(point), let start else { continue }
                if paging {
                    paging = false
                    let recent = ProcessInfo.processInfo.systemUptime-lastMoveAt < 0.12 ? velocity : 0
                    canvas.endPageDrag(velocity: recent)
                    continue
                }
                if let button = pressed, maxTravel < 12, button === self.button(at: position) {
                    button.sendActions(for: .touchUpInside)
                } else if maxTravel < 12, canvas.model.page == .dashboard, canvas.isMapPoint(position) {
                    canvas.model.open(.maps)
                } else if !mapDrag, abs(position.x-start.x) > 75, abs(position.y-start.y) < 70 {
                    canvas.swipe(position.x-start.x)
                }
            case .pinch(let scale, let center):
                guard canvas.model.page == .maps, let point = logical(center), canvas.isMapPoint(point) else { continue }
                canvas.zoom(scale, anchor: point)
            case .cancelled: reset()
            }
        }
    }
    private func reset() {
        if paging { paging = false; canvas.cancelPageDrag() }
        pressed?.isHighlighted = false; pressed = nil; start = nil; last = nil; mapDrag = false; maxTravel = 0
    }
    private func button(at point: CGPoint) -> UIButton? {
        var hit = canvas.hitTest(point, with: nil)
        while let view = hit, view !== canvas {
            if let button = view as? UIButton { return button.isEnabled ? button : nil }
            hit = view.superview
        }
        return nil
    }
}
