import SwiftUI
import MapKit

struct FacilityMapView: View {
    let facilities: [Facility]
    let showsUserLocation: Bool
    var liveLocation: CLLocation? = nil
    @Binding var selected: Facility?
    var listIsVisible = false

    var body: some View {
        // The offline harness exercises the same controls and fallback without creating a map tile client.
        if !CareFinderApp.offlineTest, let county = KernCountyBoundary.bundled {
            CountyMap(county: county, facilities: facilities, showsUserLocation: showsUserLocation,
                      liveLocation: liveLocation, selected: $selected)
                .accessibilityHint(listIsVisible ? String(localized: "Tap a pin for details") : String(localized: "Tap a pin · switch to List for offline access"))
        } else {
            ContentUnavailableView("County map unavailable", systemImage: "map",
                                   description: Text("Use List to browse facilities."))
        }
    }
}

private final class FacilityPin: MKPointAnnotation {
    let facility: Facility
    init(_ facility: Facility) {
        self.facility = facility
        super.init()
        coordinate = facility.coordinate
        title = facility.name
    }
}

private final class CountyMapView: MKMapView {
    static let initialSpanMeters: CLLocationDistance = 18_000

    let county: KernCountyBoundary
    private var fittedSize: CGSize = .zero
    private var adjustingCamera = false
    private var overviewDistance: CLLocationDistance = 0
    private var hasSetInitialRegion = false
    private var hasCenteredOnLiveLocation = false
    private var userInteracted = false

    init(county: KernCountyBoundary) {
        self.county = county
        super.init(frame: .zero)
        preferredConfiguration = MKStandardMapConfiguration(emphasisStyle: .muted)
        isRotateEnabled = false
        isPitchEnabled = false
        showsScale = true
        showsCompass = false
        register(MKMarkerAnnotationView.self, forAnnotationViewWithReuseIdentifier: "facility")
        addOverlay(county.polygon, level: .aboveRoads)
    }

    required init?(coder: NSCoder) { nil }

    override func layoutSubviews() {
        super.layoutSubviews()
        guard bounds.width > 0, bounds.height > 0, bounds.size != fittedSize else { return }
        let previousCamera = camera.copy() as? MKMapCamera
        let hadInitialRegion = hasSetInitialRegion
        let wasZoomedIn = overviewDistance > 0 && camera.centerCoordinateDistance < overviewDistance * 0.98
        fittedSize = bounds.size
        adjustingCamera = true
        setCameraBoundary(nil, animated: false)
        setCameraZoomRange(nil, animated: false)
        setVisibleMapRect(county.overview, edgePadding: .zero, animated: false)
        // MapKit fits the polygon to this screen, including landscape and split view.
        overviewDistance = camera.centerCoordinateDistance
        setCameraZoomRange(CameraZoomRange(maxCenterCoordinateDistance: overviewDistance), animated: false)
        if !hadInitialRegion {
            hasSetInitialRegion = true
            centerOn(LocationManager.defaultCoordinate, animated: false)
        } else if wasZoomedIn, let previousCamera {
            previousCamera.centerCoordinateDistance = min(previousCamera.centerCoordinateDistance, overviewDistance)
            setCamera(previousCamera, animated: false)
        }
        adjustingCamera = false
        updatePanBoundary()
    }

    func centerOnLiveLocationIfNeeded(_ location: CLLocation?) {
        guard hasSetInitialRegion, !hasCenteredOnLiveLocation, !userInteracted,
              let coordinate = location?.coordinate,
              county.contains(MKMapPoint(coordinate))
        else { return }
        hasCenteredOnLiveLocation = true
        adjustingCamera = true
        centerOn(coordinate, animated: true)
        adjustingCamera = false
        updatePanBoundary()
    }

    func noteRegionWillChange() {
        if !adjustingCamera && hasSetInitialRegion {
            userInteracted = true
        }
    }

    private func centerOn(_ coordinate: CLLocationCoordinate2D, animated: Bool) {
        let region = MKCoordinateRegion(
            center: coordinate,
            latitudinalMeters: Self.initialSpanMeters,
            longitudinalMeters: Self.initialSpanMeters
        )
        setRegion(region, animated: animated)
        if overviewDistance > 0, camera.centerCoordinateDistance > overviewDistance,
           let clamped = camera.copy() as? MKMapCamera {
            clamped.centerCoordinateDistance = overviewDistance
            setCamera(clamped, animated: false)
        }
    }

    func updatePanBoundary() {
        guard !adjustingCamera, fittedSize != .zero else { return }
        let limits = county.panBounds(for: visibleMapRect)
        adjustingCamera = true
        if cameraBoundary.map({ !MKMapRectEqualToRect($0.mapRect, limits) }) ?? true {
            setCameraBoundary(CameraBoundary(mapRect: limits), animated: false)
        }
        adjustingCamera = false
        keepCenterInCounty()
    }

    func keepCenterInCounty() {
        guard !adjustingCamera, fittedSize != .zero, let limits = cameraBoundary?.mapRect else { return }
        let point = MKMapPoint(centerCoordinate)
        // MapKit enforces the rectangular limits during the gesture. Check the
        // polygon as well so its stepped western edge is a real pan boundary.
        guard !limits.contains(point) || !county.contains(point) else { return }
        let stopped = county.constrainedCenter(point, in: limits)
        guard abs(point.x - stopped.x) > 1 || abs(point.y - stopped.y) > 1 else { return }
        adjustingCamera = true
        setCenter(stopped.coordinate, animated: false)
        adjustingCamera = false
    }
}

private struct CountyMap: UIViewRepresentable {
    let county: KernCountyBoundary
    let facilities: [Facility]
    let showsUserLocation: Bool
    let liveLocation: CLLocation?
    @Binding var selected: Facility?

    func makeCoordinator() -> Coordinator { Coordinator(selected: $selected) }

    func makeUIView(context: Context) -> CountyMapView {
        let map = CountyMapView(county: county)
        map.delegate = context.coordinator
        return map
    }

    func updateUIView(_ map: CountyMapView, context: Context) {
        map.showsUserLocation = showsUserLocation
        map.centerOnLiveLocationIfNeeded(liveLocation)
        let pins = map.annotations.compactMap { $0 as? FacilityPin }
        let visibleIDs = Set(facilities.map(\.id))
        map.removeAnnotations(pins.filter { !visibleIDs.contains($0.facility.id) })
        let existing = Dictionary(uniqueKeysWithValues: pins.map { ($0.facility.id, $0) })
        for facility in facilities {
            if let pin = existing[facility.id] {
                if pin.title != facility.name { pin.title = facility.name }
                if pin.coordinate.latitude != facility.latitude || pin.coordinate.longitude != facility.longitude {
                    pin.coordinate = facility.coordinate
                }
                if let view = map.view(for: pin) as? MKMarkerAnnotationView {
                    context.coordinator.style(view, for: facility)
                }
            } else {
                map.addAnnotation(FacilityPin(facility))
            }
        }
    }

    final class Coordinator: NSObject, MKMapViewDelegate {
        @Binding var selected: Facility?
        init(selected: Binding<Facility?>) { _selected = selected }

        func mapView(_ map: MKMapView, regionWillChangeAnimated animated: Bool) {
            (map as? CountyMapView)?.noteRegionWillChange()
        }

        func mapViewDidChangeVisibleRegion(_ map: MKMapView) {
            (map as? CountyMapView)?.keepCenterInCounty()
        }

        func mapView(_ map: MKMapView, regionDidChangeAnimated animated: Bool) {
            (map as? CountyMapView)?.updatePanBoundary()
        }

        func mapView(_ map: MKMapView, rendererFor overlay: MKOverlay) -> MKOverlayRenderer {
            guard let polygon = overlay as? MKPolygon else { return MKOverlayRenderer(overlay: overlay) }
            let renderer = MKPolygonRenderer(polygon: polygon)
            renderer.fillColor = CareFinderTheme.navyUIColor.withAlphaComponent(0.12)
            renderer.strokeColor = CareFinderTheme.navyUIColor.withAlphaComponent(0.92)
            renderer.lineWidth = 2.0
            return renderer
        }

        func mapView(_ map: MKMapView, viewFor annotation: MKAnnotation) -> MKAnnotationView? {
            guard let pin = annotation as? FacilityPin,
                  let view = map.dequeueReusableAnnotationView(withIdentifier: "facility", for: pin) as? MKMarkerAnnotationView
            else { return nil }
            style(view, for: pin.facility)
            return view
        }

        func style(_ view: MKMarkerAnnotationView, for facility: Facility) {
            let isCrisis = facility.serviceTypes.contains("crisis")
            let primaryService = facility.serviceTypes.compactMap(ServiceType.init(rawValue:)).first
            view.markerTintColor = isCrisis ? .systemRed : CareFinderTheme.navyUIColor
            view.glyphTintColor = isCrisis ? .white : CareFinderTheme.markerGlyphUIColor
            view.glyphImage = UIImage(systemName: isCrisis ? "cross.case.fill" : (primaryService?.symbolName ?? "cross.fill"))
            view.displayPriority = .required
        }

        func mapView(_ map: MKMapView, didSelect view: MKAnnotationView) {
            guard let pin = view.annotation as? FacilityPin else { return }
            selected = pin.facility
            map.deselectAnnotation(pin, animated: false)
        }
    }
}

#Preview { FacilityMapView(facilities: [], showsUserLocation: false, selected: .constant(nil)) }
