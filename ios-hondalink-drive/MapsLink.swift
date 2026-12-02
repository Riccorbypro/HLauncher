// SPDX-License-Identifier: GPL-3.0-only
import Foundation

enum ImportedDestination {
    case coordinate(Double, Double, String)
    case search(String)
    case unsupported
}

/// Transfers a destination, never another app's active navigation state.
enum MapsLink {
    static func parse(_ input: String) -> ImportedDestination {
        let text = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, text.count <= 4096 else { return .unsupported }
        let candidates = text.components(separatedBy: .whitespacesAndNewlines)
        let link = candidates.first { $0.hasPrefix("https://") || $0.hasPrefix("http://") || $0.hasPrefix("maps:") }
        guard let link else { return .search(String(text.prefix(512))) }
        guard let url = URLComponents(string: link),
              url.scheme == "maps" || ["maps.apple.com", "maps.apple"].contains(url.host?.lowercased() ?? "") else { return .unsupported }
        let fields = (url.queryItems ?? []).reduce(into: [String:String]()) {
            $0[$1.name] = $1.value?.replacingOccurrences(of: "+", with: " ")
        }
        let name = fields["name"] ?? fields["q"] ?? fields["address"] ?? "Shared destination"
        if let destination = fields["daddr"], !destination.isEmpty {
            if let coordinates = pair(destination) { return .coordinate(coordinates.0, coordinates.1, name) }
            return .search(String(destination.prefix(512)))
        }
        if let coordinate = fields["coordinate"] ?? fields["destination"], let coordinates = pair(coordinate) {
            return .coordinate(coordinates.0, coordinates.1, name)
        }
        // `ll` alone can be only the map's viewport. Require a named pin.
        if let center = fields["ll"], fields["q"] != nil, let coordinates = pair(center) {
            return .coordinate(coordinates.0, coordinates.1, name)
        }
        if let query = fields["address"] ?? fields["q"], !query.isEmpty {
            return .search(String(query.prefix(512)))
        }
        // Opaque short links and auid-only URLs have no exposed coordinates.
        return .unsupported
    }
    private static func pair(_ text: String) -> (Double, Double)? {
        let values = text.split(separator:",").map { $0.trimmingCharacters(in:.whitespaces) }
        guard values.count == 2, let latitude=Double(values[0]), let longitude=Double(values[1]),
              latitude.isFinite, longitude.isFinite, (-90...90).contains(latitude),
              (-180...180).contains(longitude) else { return nil }
        return (latitude, longitude)
    }
}
