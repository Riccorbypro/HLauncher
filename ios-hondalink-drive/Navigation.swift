// SPDX-License-Identifier: GPL-3.0-only
import MapKit
import CoreLocation

struct SavedPlace: Codable {
    let name: String
    let latitude: Double
    let longitude: Double
    var item: MKMapItem {
        let item = MKMapItem(location: CLLocation(latitude: latitude, longitude: longitude), address: nil)
        item.name = name
        return item
    }
    init(_ item: MKMapItem) {
        name = item.name ?? "Destination"
        latitude = item.location.coordinate.latitude
        longitude = item.location.coordinate.longitude
    }
}

final class NavigationModel: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private var search: MKLocalSearch?
    private var directions: MKDirections?
    private var searchID = UUID()
    private var routeID = UUID()
    private var lastReroute = Date.distantPast
    private var routeOrigin: CLLocationCoordinate2D?
    var changed: (() -> Void)?
    var selected: (() -> Void)?
    private(set) var location: CLLocation?
    private(set) var results: [MKMapItem] = []
    private(set) var destination: MKMapItem?
    private(set) var route: MKRoute?
    private(set) var navigating = false
    private(set) var arrived = false
    private(set) var backgroundUpdatesEnabled = false
    private(set) var searching = false
    private(set) var loadingRoute = false
    private(set) var progress: CLLocationDistance = 0
    private(set) var status = "Choose a destination on your iPhone"
    private(set) var recent: [SavedPlace] = []
    private(set) var favorites: [String: SavedPlace] = [:]
    var locationPermission: String {
        switch manager.authorizationStatus {
        case .authorizedAlways, .authorizedWhenInUse: "Location enabled"
        case .denied, .restricted: "Location denied — enable it in iPhone Settings"
        default: "Allow location to show your position and driving directions"
        }
    }
    var remainingDistance: CLLocationDistance { max(0, (route?.distance ?? 0) - progress) }
    var remainingTime: TimeInterval {
        guard let route, route.distance > 0 else { return 0 }
        return max(0, route.expectedTravelTime * remainingDistance / route.distance)
    }
    var nextInstruction: String {
        guard let route else { return status }
        var distance: CLLocationDistance = 0
        for step in route.steps where !step.instructions.isEmpty {
            distance += step.distance
            if distance > progress + 15 { return step.instructions }
        }
        return navigating ? "Approaching destination" : "Route ready"
    }

    override init() {
        super.init()
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyBestForNavigation
        manager.activityType = .automotiveNavigation
        manager.distanceFilter = 5
        let defaults = UserDefaults.standard
        if let data = defaults.data(forKey: "recentPlaces"),
           let values = try? JSONDecoder().decode([SavedPlace].self, from: data) { recent = values }
        if let data = defaults.data(forKey: "favoritePlaces"),
           let values = try? JSONDecoder().decode([String: SavedPlace].self, from: data) { favorites = values }
    }

    func requestLocation() {
        manager.requestWhenInUseAuthorization()
        if [.authorizedAlways, .authorizedWhenInUse].contains(manager.authorizationStatus) {
            manager.startUpdatingLocation()
        }
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        if [.authorizedAlways, .authorizedWhenInUse].contains(manager.authorizationStatus) {
            manager.startUpdatingLocation()
        } else {
            manager.stopUpdatingLocation(); location = nil
            setBackgroundNavigation(false)
            if navigating { navigating = false; status = locationPermission }
        }
        changed?()
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        status = "Location: \(error.localizedDescription)"; changed?()
    }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let fix = locations.last, fix.horizontalAccuracy >= 0,
              abs(fix.timestamp.timeIntervalSinceNow) < 15 else { return }
        location = fix
        if navigating, let route, fix.horizontalAccuracy < 65 {
            updateProgress(fix, route: route)
        } else if destination != nil && route == nil && !loadingRoute {
            calculateRoute()
        }
        changed?()
    }

    func find(_ text: String) {
        search?.cancel(); searchID = UUID()
        let query = text.trimmingCharacters(in: .whitespacesAndNewlines)
        results = []; searching = false
        guard !query.isEmpty else { status = "Choose a destination on your iPhone"; changed?(); return }
        searching = true; status = "Searching…"; changed?()
        let request = MKLocalSearch.Request(); request.naturalLanguageQuery = query
        if let location {
            request.region = MKCoordinateRegion(center: location.coordinate,
                latitudinalMeters: 45000, longitudinalMeters: 45000)
        }
        let id = searchID
        let operation = MKLocalSearch(request: request); search = operation
        operation.start { [weak self] response, error in
            DispatchQueue.main.async {
                guard let self, self.searchID == id else { return }
                self.searching = false
                self.results = Array((response?.mapItems ?? []).prefix(12))
                self.status = error.map { "Search unavailable: \($0.localizedDescription)" }
                    ?? (self.results.isEmpty ? "No places found" : "Choose a result")
                self.changed?()
            }
        }
    }

    func choose(_ item: MKMapItem) {
        directions?.cancel(); routeID = UUID()
        destination = item; route = nil; progress = 0; navigating = false; arrived = false
        setBackgroundNavigation(false)
        let saved = SavedPlace(item)
        recent.removeAll { abs($0.latitude - saved.latitude) < 0.00001 && abs($0.longitude - saved.longitude) < 0.00001 }
        recent.insert(saved, at: 0); recent = Array(recent.prefix(8))
        UserDefaults.standard.set(try? JSONEncoder().encode(recent), forKey: "recentPlaces")
        selected?(); calculateRoute()
    }

    func importDestination(_ text: String) {
        switch MapsLink.parse(text) {
        case .coordinate(let latitude, let longitude, let name):
            let item = MKMapItem(location: CLLocation(latitude: latitude, longitude: longitude), address: nil)
            item.name = name; choose(item)
        case .search(let query): find(query)
        case .unsupported:
            status = "This link has no readable destination. Copy the place’s address instead, then tap Paste."
            changed?()
        }
    }

    func saveFavorite(_ name: String) {
        guard let destination else { return }
        favorites[name] = SavedPlace(destination)
        UserDefaults.standard.set(try? JSONEncoder().encode(favorites), forKey: "favoritePlaces")
        changed?()
    }

    func calculateRoute(continuing: Bool = false) {
        guard let destination else { return }
        guard let location, abs(location.timestamp.timeIntervalSinceNow) < 30,
              location.horizontalAccuracy < 150 else {
            status = "Waiting for a recent GPS fix. Allow location on the iPhone."
            loadingRoute = false; changed?(); return
        }
        directions?.cancel(); routeID = UUID()
        let id = routeID
        let request = MKDirections.Request()
        request.source = MKMapItem(location: location, address: nil)
        request.destination = destination; request.transportType = .automobile
        request.requestsAlternateRoutes = false
        loadingRoute = true; status = continuing ? "Updating route…" : "Finding driving route…"
        changed?()
        let operation = MKDirections(request: request); directions = operation
        operation.calculate { [weak self] response, error in
            DispatchQueue.main.async {
                guard let self, self.routeID == id else { return }
                self.loadingRoute = false
                if let route = response?.routes.first {
                    self.route = route; self.progress = 0
                    self.routeOrigin = location.coordinate
                    self.status = continuing ? "Following route" : "Route ready"
                } else {
                    self.status = "Directions unavailable: \(error?.localizedDescription ?? "No driving route")"
                }
                self.changed?()
            }
        }
    }

    func begin() {
        guard route != nil, let location, abs(location.timestamp.timeIntervalSinceNow) < 15 else {
            status = "A route and current GPS location are required"; changed?(); return
        }
        if let routeOrigin, location.distance(from: CLLocation(latitude: routeOrigin.latitude,
                                                               longitude: routeOrigin.longitude)) > 100 {
            status = "Position changed; updating the route before starting"
            calculateRoute(); return
        }
        navigating = true; arrived = false; status = "Following route"; lastReroute = Date()
        setBackgroundNavigation(true); changed?()
    }

    func end() {
        directions?.cancel(); routeID = UUID(); loadingRoute = false
        navigating = false; arrived = false; route = nil; destination = nil; progress = 0
        setBackgroundNavigation(false)
        status = "Choose a destination on your iPhone"; changed?()
    }

    private func updateProgress(_ fix: CLLocation, route: MKRoute) {
        let points = route.polyline.points()
        guard route.polyline.pointCount > 1 else { return }
        let position = MKMapPoint(fix.coordinate)
        var along: Double = 0, bestDistance = Double.greatestFiniteMagnitude
        var bestAlong = progress
        for index in 1..<route.polyline.pointCount {
            let a = points[index - 1], b = points[index]
            let segment = a.distance(to: b)
            defer { along += segment }
            guard along + segment >= progress - 100, along <= progress + 1500 else { continue }
            let dx = b.x - a.x, dy = b.y - a.y
            let denominator = dx * dx + dy * dy
            let t = denominator > 0 ? min(1, max(0, ((position.x-a.x)*dx + (position.y-a.y)*dy) / denominator)) : 0
            let distance = position.distance(to: MKMapPoint(x: a.x+t*dx, y: a.y+t*dy))
            if distance < bestDistance { bestDistance = distance; bestAlong = along + t * segment }
        }
        if bestDistance < max(45, fix.horizontalAccuracy * 1.5) {
            progress = max(progress, min(route.distance, bestAlong))
        } else if bestDistance > 120 && Date().timeIntervalSince(lastReroute) > 30 && !loadingRoute {
            lastReroute = Date(); calculateRoute(continuing: true)
        }
        let endpoint = points[route.polyline.pointCount-1].coordinate
        if remainingDistance < 40,
           fix.distance(from: CLLocation(latitude: endpoint.latitude, longitude: endpoint.longitude)) < 40 {
            status = "You’ve arrived"; navigating = false; arrived = true
            setBackgroundNavigation(false)
        }
    }

    private func setBackgroundNavigation(_ enabled: Bool) {
        backgroundUpdatesEnabled = enabled
        #if !targetEnvironment(macCatalyst)
        manager.allowsBackgroundLocationUpdates = enabled
        manager.showsBackgroundLocationIndicator = enabled
        manager.pausesLocationUpdatesAutomatically = !enabled
        if enabled { manager.startUpdatingLocation() }
        #endif
    }
}

func distanceText(_ meters: Double) -> String {
    let formatter = MeasurementFormatter(); formatter.unitOptions = .naturalScale
    formatter.unitStyle = .short
    formatter.numberFormatter.maximumFractionDigits = meters > 1000 ? 1 : 0
    return formatter.string(from: Measurement(value: max(0, meters), unit: UnitLength.meters))
}

func durationText(_ seconds: Double) -> String {
    let minutes = max(1, Int(ceil(seconds / 60)))
    return minutes >= 60 ? "\(minutes / 60) hr \(minutes % 60) min" : "\(minutes) min"
}
