import CoreLocation
import Observation

@MainActor @Observable final class LocationManager: NSObject, CLLocationManagerDelegate {
    static let defaultZipCode = "93301"
    static let defaultCoordinate = CLLocationCoordinate2D(latitude: 35.3733, longitude: -119.0187)
    static var defaultLocation: CLLocation {
        CLLocation(latitude: defaultCoordinate.latitude, longitude: defaultCoordinate.longitude)
    }

    private let manager = CLLocationManager()
    private(set) var liveLocation: CLLocation?
    private(set) var status: CLAuthorizationStatus = .notDetermined
    private(set) var message = String(localized: "Distances are from \(defaultZipCode) until you share your location.")

    var location: CLLocation { liveLocation ?? Self.defaultLocation }
    var usingDefaultLocation: Bool { liveLocation == nil }

    override init() {
        super.init()
        guard !CareFinderApp.offlineTest else {
            message = String(localized: "Location unavailable. Distances are from \(Self.defaultZipCode).")
            return
        }
        manager.delegate = self
        manager.desiredAccuracy = kCLLocationAccuracyKilometer
        status = manager.authorizationStatus
        if status == .denied || status == .restricted {
            message = String(localized: "Location unavailable. Distances are from \(Self.defaultZipCode).")
        }
    }
    var authorized: Bool { status == .authorizedWhenInUse || status == .authorizedAlways }
    func request() {
        guard !CareFinderApp.offlineTest else { return }
        if status == .notDetermined { manager.requestWhenInUseAuthorization() }
        else if authorized { manager.requestLocation() }
    }
    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        Task { @MainActor [weak self] in
            guard let self else { return }
            status = self.manager.authorizationStatus
            if authorized { self.manager.requestLocation() }
            else if status != .notDetermined {
                liveLocation = nil
                message = String(localized: "Location unavailable. Distances are from \(Self.defaultZipCode).")
            }
        }
    }
    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let latest = locations.last, latest.horizontalAccuracy >= 0,
              abs(latest.timestamp.timeIntervalSinceNow) < 300 else { return }
        Task { @MainActor [weak self] in
            guard let self, authorized else { return }
            liveLocation = latest
            message = String(localized: "Sorted by approximate straight-line distance.")
        }
    }
    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        Task { @MainActor [weak self] in
            self?.liveLocation = nil
            self?.message = String(localized: "Location unavailable. Distances are from \(Self.defaultZipCode).")
        }
    }
}
