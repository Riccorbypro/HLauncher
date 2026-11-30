// SPDX-License-Identifier: GPL-3.0-only
import UIKit

#if !DRIVE_RENDER
@main
#endif
final class DriveAppDelegate: UIResponder, UIApplicationDelegate {
    let model = DriveModel()
    func application(_ application: UIApplication, didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        application.isIdleTimerDisabled = true
        model.start()
        return true
    }
}

@objc(DriveSceneDelegate)
final class DriveSceneDelegate: UIResponder, UIWindowSceneDelegate {
    var window: UIWindow?
    private var model: DriveModel { (UIApplication.shared.delegate as! DriveAppDelegate).model }
    private var external = false
    private var searchPresenter: ParkedSearchPresenter?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options connectionOptions: UIScene.ConnectionOptions) {
        guard let scene = scene as? UIWindowScene else { return }
        external = session.role == .windowExternalDisplayNonInteractive
        let controller: UIViewController
        if external {
            model.displayLab.releaseRetainedWindow()
            model.hdmi.attach(scene.screen)
            let host = CanvasHost(model: model, external: true)
            model.externalCanvas = host
            controller = UIViewController(); controller.view = host
        } else {
            let tabs = UITabBarController()
            let connection = UINavigationController(rootViewController: ConnectionController(model: model))
            connection.tabBarItem = UITabBarItem(title: "Connection", image: UIImage(systemName: "cable.connector"), tag: 0)
            let destinations = UINavigationController(rootViewController: DestinationsController(model: model))
            destinations.tabBarItem = UITabBarItem(title: "Destinations", image: UIImage(systemName: "map"), tag: 1)
            let music = UINavigationController(rootViewController: PhoneMusicController(model: model))
            music.tabBarItem = UITabBarItem(title: "Now Playing", image: UIImage(systemName: "music.note"), tag: 2)
            tabs.viewControllers = [connection, destinations, music]
            controller = tabs
        }
        let window = UIWindow(windowScene: scene)
        window.overrideUserInterfaceStyle = .dark
        window.rootViewController = controller; self.window = window
        if external { window.isHidden = false } else { window.makeKeyAndVisible() }
        if !external {
            model.displayLab.setRegistrationHost(controller)
            searchPresenter = ParkedSearchPresenter(model: model, root: controller)
        }
        if !external { for context in connectionOptions.urlContexts { model.handleIncomingURL(context.url, coldLaunch: true) } }
        model.notify()
    }

    func sceneDidDisconnect(_ scene: UIScene) {
        if external {
            model.cancelInput()
            if !model.displayLab.retainOnDisconnect(window, scene: scene as? UIWindowScene) { model.externalCanvas = nil; model.hdmi.detach() }
            model.radio.addLog("HDMI scene disconnected")
        }
        window = nil
        searchPresenter = nil
    }
    func sceneDidBecomeActive(_ scene: UIScene) {
        if external { model.hdmi.apply() }
        else { model.phoneDidBecomeActive() }
        model.notify()
    }
    func sceneWillResignActive(_ scene: UIScene) { model.cancelInput() }
    func sceneDidEnterBackground(_ scene: UIScene) {
        model.cancelInput()
        if external { model.radio.addLog("HDMI scene backgrounded by iOS; retaining its window") }
        else { model.phoneDidEnterBackground() }
    }
    func scene(_ scene: UIScene, openURLContexts URLContexts: Set<UIOpenURLContext>) {
        for context in URLContexts {
            model.handleIncomingURL(context.url)
        }
    }
}

/// The system keyboard belongs to the interactive iPhone scene. Radio requests
/// can present it only with current, positive parking evidence.
final class ParkedSearchPresenter: NSObject, UITextFieldDelegate {
    private let model: DriveModel
    private weak var root: UIViewController?
    private var observer: NSObjectProtocol?
    private var handled: UUID?
    private(set) weak var alert: UIAlertController?
    init(model: DriveModel, root: UIViewController) {
        self.model = model; self.root = root
        super.init()
        observer = NotificationCenter.default.addObserver(forName: DriveModel.changed, object: model, queue: .main) { [weak self] _ in self?.update() }
    }
    deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }
    private func update() {
        if let alert, !model.parkedKeyboardAllowed || !model.destinationsVisible || (model.page != .maps && model.page != .dashboard) {
            model.searchDraft = alert.textFields?.first?.text ?? ""
            self.alert = nil
            alert.dismiss(animated: false)
            if !model.parkedKeyboardAllowed { model.requirePhoneInput() }
            else { model.dismissSearchRequest() }
            return
        }
        guard alert == nil, let id = model.searchRequest, handled != id,
              model.parkedKeyboardAllowed, var host = root, host.viewIfLoaded?.window != nil else { return }
        while let presented = host.presentedViewController { host = presented }
        guard !(host is UIAlertController) else { return }
        let dialog = UIAlertController(title: "Destination", message: nil, preferredStyle: .alert)
        dialog.addTextField { [weak self] field in
            field.placeholder = "Place or address"; field.text = self?.model.searchDraft
            field.keyboardType = .default; field.returnKeyType = .search
            field.textContentType = .fullStreetAddress; field.autocorrectionType = .no
            field.clearButtonMode = .whileEditing; field.delegate = self
        }
        dialog.addAction(UIAlertAction(title: "Cancel", style: .cancel) { [weak self, weak dialog] _ in
            guard let self else { return }
            self.model.searchDraft = dialog?.textFields?.first?.text ?? ""
            self.alert = nil; self.model.dismissSearchRequest()
        })
        dialog.addAction(UIAlertAction(title: "Search", style: .default) { [weak self] _ in self?.submit() })
        handled = id; alert = dialog
        host.present(dialog, animated: true) { [weak self, weak dialog] in
            guard let self, let dialog, self.alert === dialog, self.model.parkedKeyboardAllowed else { return }
            dialog.textFields?.first?.becomeFirstResponder()
        }
    }
    private func submit() {
        guard let dialog = alert else { return }
        let query = dialog.textFields?.first?.text ?? ""
        alert = nil
        if !model.submitParkedSearch(query) { model.searchDraft = query }
        dialog.dismiss(animated: true)
    }
    func textFieldShouldReturn(_ textField: UITextField) -> Bool { submit(); return false }
}

final class ConnectionController: UITableViewController {
    let model: DriveModel
    private var observer: NSObjectProtocol?
    private var reloadPending = false
    private func scheduleReload() {
        guard !reloadPending, viewIfLoaded?.window != nil else { return }
        reloadPending = true
        DispatchQueue.main.asyncAfter(deadline: .now()+0.25) { [weak self] in
            guard let self else { return }; self.reloadPending = false
            if self.viewIfLoaded?.window != nil { self.tableView.reloadData() }
        }
    }
    init(model: DriveModel) { self.model = model; super.init(style: .insetGrouped) }
    required init?(coder: NSCoder) { nil }
    override func viewDidLoad() {
        super.viewDidLoad(); title = "HondaLink Drive"
        navigationItem.rightBarButtonItem = UIBarButtonItem(title: "Preview", primaryAction: UIAction { [weak self] _ in self?.preview() })
        observer = NotificationCenter.default.addObserver(forName: DriveModel.changed, object: model, queue: .main) { [weak self] _ in
            self?.scheduleReload()
        }
    }
    deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }
    override func numberOfSections(in tableView: UITableView) -> Int { 6 }
    override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int { [3,2,2,3,2,3][section] }
    override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? {
        ["Radio connection", "HDMI display", "Permissions", "Spotify", "Diagnostics", "Display experiments"][section]
    }
    override func tableView(_ tableView: UITableView, titleForFooterInSection section: Int) -> String? {
        switch section {
        case 0: "Pair with HandsFreeLink, connect HDMI, and select HondaLink on the radio. Calls use the existing Bluetooth connection."
        case 1: "720×480 canvas, fitted to the connected display"
        case 2: "Location supports navigation. Music access is optional."
        case 3: "Connect opens Spotify and may resume your last song. Add your public Client ID when available. No Client Secret is needed."
        case 5: "Tests are off after relaunch. Compare one switch at a time, then both. iOS still controls presentation. Dark phone keeps Drive foregrounded; it does not lock the phone."
        default: "HondaLink Drive 0.4.0 · iOS 26 and later"
        }
    }
    override func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = UITableViewCell(style: .subtitle, reuseIdentifier: nil)
        cell.textLabel?.numberOfLines = 0; cell.detailTextLabel?.numberOfLines = 0
        let row = indexPath.row
        switch indexPath.section {
        case 0:
            if row == 0 { cell.textLabel?.text = model.radio.status; cell.imageView?.image = UIImage(systemName: model.radio.ready ? "checkmark.circle.fill" : "link") }
            if row == 1 { cell.textLabel?.text = "Radio touch"; cell.detailTextLabel?.text = "\(model.radio.frames) frames · \(model.radio.lastTouch)" }
            if row == 2 { cell.textLabel?.text = "Reconnect HondaLink"; cell.textLabel?.textColor = .systemBlue }
        case 1:
            cell.textLabel?.text = row == 0 ? model.hdmi.status : "Recheck display mode"
            cell.detailTextLabel?.text = row == 0 ? nil : "Use an available matching display mode"
        case 2:
            cell.textLabel?.text = row == 0 ? "Allow location" : "Allow Apple Music"
            cell.detailTextLabel?.text = row == 0 ? model.navigation.locationPermission : model.appleMusic.source == .appleMusic ? "Apple Music connected" : "Control the Music app"
        case 3:
            let spotify = model.spotifyMusic.spotify!
            cell.textLabel?.text = ["Spotify Client ID", spotify.actionTitle, "Disconnect Spotify"][row]
            cell.detailTextLabel?.text = row == 0 ? (spotify.clientID.isEmpty ? "Not configured" : spotify.clientID) : row == 1 ? spotify.status : nil
            cell.accessoryType = row == 0 ? .disclosureIndicator : .none
        case 5:
            cell.textLabel?.text = ["iOS 27 display registration", "Retain HDMI window on exit", "Dark phone screen"][row]
            if row == 0 {
                cell.accessoryType = model.displayLab.registrationEnabled ? .checkmark : .none
                cell.detailTextLabel?.text = model.displayLab.registrationSupported ? model.displayLab.status : "Not available on this runtime"
            } else if row == 1 {
                cell.accessoryType = model.displayLab.retentionEnabled ? .checkmark : .none
                cell.detailTextLabel?.text = "Retain the canvas when iOS disconnects the scene; experimental"
            } else { cell.detailTextLabel?.text = "Keep Drive open with a dark phone display; tap to return" }
        default:
            cell.textLabel?.text = row == 0 ? "Vehicle data" : "View connection log"
            cell.detailTextLabel?.text = row == 0 ? model.radio.vehicleText : "Display, radio and playback details"
        }
        return cell
    }
    override func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: true)
        switch (indexPath.section, indexPath.row) {
        case (0,2): model.radio.reconnect()
        case (1,1): model.hdmi.apply(resetAttempts: true)
        case (2,0): model.navigation.requestLocation()
        case (2,1): model.appleMusic.authorizeAppleMusic()
        case (3,0):
            let alert = UIAlertController(title: "Spotify Client ID", message: "Register redirect URI:\n\(SpotifyConnection.redirect)\n\nBundle ID: \(Bundle.main.bundleIdentifier ?? "dev.hlauncher.hondalinkdrive")\n\nPaste only the public Client ID.", preferredStyle: .alert)
            alert.addTextField { field in
                field.text = self.model.spotifyMusic.spotify?.clientID; field.placeholder = "32-character Client ID"
                field.autocapitalizationType = .none; field.autocorrectionType = .no
            }
            alert.addAction(UIAlertAction(title: "Cancel", style: .cancel))
            alert.addAction(UIAlertAction(title: "Save", style: .default) { [weak self, weak alert] _ in
                self?.model.spotifyMusic.spotify?.configure(alert?.textFields?.first?.text ?? "")
            })
            present(alert, animated: true)
        case (3,1):
            let spotify = model.spotifyMusic.spotify!
            if spotify.linked { spotify.reconnect() } else { spotify.authorize() }
        case (3,2): model.spotifyMusic.spotify?.unlink()
        case (5,0): model.displayLab.toggleRegistration()
        case (5,1): model.displayLab.toggleRetention()
        case (5,2):
            let controller = DarkPhoneController(); controller.modalPresentationStyle = .fullScreen
            present(controller, animated: false)
        case (4,1):
            let controller = UIViewController(); controller.title = "Connection log"
            let field = UITextView(); field.isEditable = false; field.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
            field.text = model.exportLog(); controller.view = field
            controller.navigationItem.rightBarButtonItem = UIBarButtonItem(title: "Copy", primaryAction: UIAction { [weak self] _ in
                UIPasteboard.general.string = self?.model.exportLog()
            })
            navigationController?.pushViewController(controller, animated: true)
        default: break
        }
    }
    private func preview() {
        let controller = UIViewController(); controller.title = "HDMI preview"
        controller.view = CanvasHost(model: model, external: false)
        let navigation = UINavigationController(rootViewController: controller)
        controller.navigationItem.leftBarButtonItem = UIBarButtonItem(systemItem: .done, primaryAction: UIAction { [weak navigation] _ in navigation?.dismiss(animated: true) })
        present(navigation, animated: true)
    }
}

final class DestinationsController: UITableViewController, UISearchBarDelegate {
    let model: DriveModel
    private let search = UISearchController(searchResultsController: nil)
    private var observer: NSObjectProtocol?
    init(model: DriveModel) { self.model = model; super.init(style: .insetGrouped) }
    required init?(coder: NSCoder) { nil }
    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated)
        if !search.isActive, search.searchBar.text?.isEmpty != false, !model.searchDraft.isEmpty {
            search.searchBar.text = model.searchDraft
        }
    }
    override func viewDidLoad() {
        super.viewDidLoad(); title = "Destinations"
        search.searchBar.placeholder = "Place or address"; search.searchBar.delegate = self
        search.obscuresBackgroundDuringPresentation = false
        navigationItem.searchController = search; navigationItem.hidesSearchBarWhenScrolling = false
        navigationItem.rightBarButtonItem = UIBarButtonItem(title: "Location", primaryAction: UIAction { [weak self] _ in self?.model.navigation.requestLocation() })
        navigationItem.leftBarButtonItem = UIBarButtonItem(title: "Paste", primaryAction: UIAction { [weak self] _ in
            guard let self, let text = UIPasteboard.general.string else { return }
            self.model.destinationOffset = 0
            self.model.navigation.importDestination(text)
        })
        observer = NotificationCenter.default.addObserver(forName: DriveModel.changed, object: model, queue: .main) { [weak self] _ in
            guard let self, self.viewIfLoaded?.window != nil else { return }; self.tableView.reloadData()
        }
    }
    deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }
    func searchBarSearchButtonClicked(_ searchBar: UISearchBar) {
        model.destinationOffset = 0; model.navigation.find(searchBar.text ?? "")
        searchBar.resignFirstResponder()
    }
    func searchBarCancelButtonClicked(_ searchBar: UISearchBar) { model.navigation.find("") }
    override func numberOfSections(in tableView: UITableView) -> Int { 3 }
    override func tableView(_ tableView: UITableView, numberOfRowsInSection section: Int) -> Int {
        if section == 0 { return model.navigation.destination == nil ? 1 : 4 }
        if section == 1 { return 2 }
        return model.navigation.results.isEmpty ? model.navigation.recent.count : model.navigation.results.count
    }
    override func tableView(_ tableView: UITableView, titleForHeaderInSection section: Int) -> String? {
        ["Route", "Saved destinations", model.navigation.results.isEmpty ? "Recent places" : "Search results"][section]
    }
    override func tableView(_ tableView: UITableView, titleForFooterInSection section: Int) -> String? {
        if section == 0 { return model.navigation.status }
        if section == 1 { return "Copy a place link or address from Apple Maps, then tap Paste" }
        return nil
    }
    override func tableView(_ tableView: UITableView, cellForRowAt indexPath: IndexPath) -> UITableViewCell {
        let cell = UITableViewCell(style: .subtitle, reuseIdentifier: nil)
        cell.textLabel?.numberOfLines = 2; cell.detailTextLabel?.numberOfLines = 2
        let nav = model.navigation
        switch indexPath.section {
        case 0:
            if nav.destination == nil { cell.textLabel?.text = "Search above to choose a destination"; cell.detailTextLabel?.text = nav.locationPermission }
            else {
                cell.textLabel?.text = [nav.destination?.name ?? "Destination", nav.arrived ? "Finish route" : nav.navigating ? "End navigation" : "Start navigation", "Save as Home", "Save as Work"][indexPath.row]
                if indexPath.row == 0 { cell.detailTextLabel?.text = nav.route.map { _ in "\(durationText(nav.remainingTime)) · \(distanceText(nav.remainingDistance))" } ?? nav.status }
            }
        case 1:
            let key = indexPath.row == 0 ? "Home" : "Work"
            cell.textLabel?.text = key; cell.detailTextLabel?.text = nav.favorites[key]?.name ?? "Choose a destination, then Save as \(key)"
            cell.imageView?.image = UIImage(systemName: key == "Home" ? "house.fill" : "briefcase.fill")
        default:
            if nav.results.isEmpty { cell.textLabel?.text = nav.recent[indexPath.row].name }
            else {
                let item = nav.results[indexPath.row]; cell.textLabel?.text = item.name
                cell.detailTextLabel?.text = item.address?.fullAddress
            }
        }
        return cell
    }
    override func tableView(_ tableView: UITableView, didSelectRowAt indexPath: IndexPath) {
        tableView.deselectRow(at: indexPath, animated: true)
        let nav = model.navigation
        switch indexPath.section {
        case 0:
            guard nav.destination != nil else { return }
            if indexPath.row == 1 { nav.navigating || nav.arrived ? nav.end() : nav.begin() }
            if indexPath.row == 2 { nav.saveFavorite("Home") }
            if indexPath.row == 3 { nav.saveFavorite("Work") }
        case 1:
            if let place = nav.favorites[indexPath.row == 0 ? "Home" : "Work"] { nav.choose(place.item) }
        default:
            nav.choose(nav.results.isEmpty ? nav.recent[indexPath.row].item : nav.results[indexPath.row])
            search.isActive = false
        }
    }
}

final class PhoneMusicController: UIViewController {
    let model: DriveModel
    private let titleLabel = driveLabel(28, weight: .medium)
    private let artistLabel = driveLabel(20, color: .secondaryLabel)
    private let statusLabel = driveLabel(15, color: .secondaryLabel)
    private let art = UIImageView()
    private var observer: NSObjectProtocol?
    init(model: DriveModel) { self.model = model; super.init(nibName: nil, bundle: nil) }
    required init?(coder: NSCoder) { nil }
    override func viewDidLoad() {
        super.viewDidLoad(); title = "Now Playing"; view.backgroundColor = .systemBackground
        art.contentMode = .scaleAspectFit; art.layer.cornerRadius = 18; art.clipsToBounds = true
        art.backgroundColor = .secondarySystemBackground
        let previous = driveButton("backward.fill") { [weak self] in self?.model.nowPlayingMusic.previous() }
        let play = driveButton("playpause.fill", size: 38) { [weak self] in self?.model.nowPlayingMusic.toggle() }
        let next = driveButton("forward.fill") { [weak self] in self?.model.nowPlayingMusic.next() }
        let controls = UIStackView(arrangedSubviews: [previous, play, next]); controls.distribution = .fillEqually
        controls.heightAnchor.constraint(equalToConstant: 64).isActive = true
        titleLabel.numberOfLines = 2; artistLabel.numberOfLines = 2; statusLabel.numberOfLines = 0
        let stack = UIStackView(arrangedSubviews: [art, titleLabel, artistLabel, controls])
        stack.axis = .vertical; stack.spacing = 16; stack.translatesAutoresizingMaskIntoConstraints = false
        controls.arrangedSubviews.forEach { ($0 as? UIButton)?.isEnabled = model.nowPlayingMusic.canControl }
        let scroll = UIScrollView(); scroll.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(scroll); scroll.addSubview(stack)
        NSLayoutConstraint.activate([
            scroll.topAnchor.constraint(equalTo: view.safeAreaLayoutGuide.topAnchor), scroll.bottomAnchor.constraint(equalTo: view.safeAreaLayoutGuide.bottomAnchor),
            scroll.leadingAnchor.constraint(equalTo: view.leadingAnchor), scroll.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            stack.topAnchor.constraint(equalTo: scroll.contentLayoutGuide.topAnchor, constant: 20),
            stack.bottomAnchor.constraint(equalTo: scroll.contentLayoutGuide.bottomAnchor, constant: -20),
            stack.leadingAnchor.constraint(equalTo: scroll.frameLayoutGuide.leadingAnchor, constant: 28),
            stack.trailingAnchor.constraint(equalTo: scroll.frameLayoutGuide.trailingAnchor, constant: -28),
            art.heightAnchor.constraint(equalToConstant: 220)
        ])
        observer = NotificationCenter.default.addObserver(forName: DriveModel.changed, object: model, queue: .main) { [weak self, weak controls] _ in
            guard let self else { return }; self.refresh()
            controls?.arrangedSubviews.forEach { ($0 as? UIButton)?.isEnabled = self.model.nowPlayingMusic.canControl }
        }
        refresh()
    }
    deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }
    private func refresh() {
        let music = model.nowPlayingMusic
        titleLabel.text = music.canControl ? music.title : nil
        artistLabel.text = music.canControl ? music.artist : nil
        art.image = music.canControl ? music.artwork : nil
        art.backgroundColor = music.canControl ? .secondarySystemBackground : .clear
        statusLabel.text = nil
    }
}
