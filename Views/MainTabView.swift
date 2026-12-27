import SwiftUI
import SwiftData

struct MainTabView: View {
    @Query private var facilities: [Facility]
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.horizontalSizeClass) private var widthClass
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var location = LocationManager()
    @State private var search = ""
    @State private var category: ServiceType?
    @State private var favoritesOnly = false
    @State private var showMap = true
    @State private var selected: Facility?
    @State private var crisis = false
    @State private var info = false
    @State private var preferDistance = true
    @State private var showLocationStatus = false

    private var showsBoth: Bool {
        !CareFinderApp.offlineTest && widthClass == .regular && !typeSize.isAccessibilitySize
    }

    var body: some View {
        let available = favoritesOnly ? facilities.filter(\.isFavorite) : facilities
        let results = FacilityQuery.results(available, search: search, category: category,
                                            location: preferDistance ? location.location : nil)
        NavigationStack {
            VStack(spacing: 0) {
                ServiceFilter(category: $category, favoritesOnly: $favoritesOnly)
                directoryControls(count: results.count)
                if favoritesOnly && available.isEmpty {
                    ContentUnavailableView {
                        Label("No favorites yet", systemImage: "star")
                    } description: {
                        Text("Open a facility and tap the star to save it on this device.")
                    } actions: {
                        Button("Show all facilities") { clearFilters() }
                    }
                } else if results.isEmpty {
                    ContentUnavailableView {
                        Label("No matching services", systemImage: "magnifyingglass")
                    } actions: {
                        Button("Clear search and filters") { clearFilters() }
                    }
                } else {
                    directory(results)
                }
            }
            .navigationTitle("Care Finder")
            .navigationBarTitleDisplayMode(.inline)
            .searchable(text: $search, prompt: "Name, city, or ZIP")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("Directory status and refresh", systemImage: "info.circle") { info = true }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Crisis Help") { crisis = true }
                        .font(.subheadline.bold())
                        .buttonStyle(.borderedProminent)
                        .foregroundStyle(.white)
                        .tint(Color(red: 0.16, green: 0.32, blue: 0.08))
                }
            }
            .alert("Location unavailable", isPresented: $showLocationStatus) {
                Button("OK", role: .cancel) {}
            } message: {
                Text(location.message)
            }
            .sheet(item: $selected) { FacilityDetailSheet(facility: $0) }
            .sheet(isPresented: $crisis) { CrisisHelpSheet() }
            .sheet(isPresented: $info) {
                DirectoryInfoSheet(count: facilities.count, latestUpdated: facilities.map(\.lastUpdated).max())
            }
            .task { location.request() }
            .onChange(of: scenePhase) { _, phase in
                if phase == .active && location.authorized { location.request() }
            }
        }
        .tint(CareFinderTheme.interactiveTint)
    }

    private func clearFilters() {
        search = ""
        category = nil
        favoritesOnly = false
    }

    private func directoryControls(count: Int) -> some View {
        let results = count == 1 ? String(localized: "1 result") : String(localized: "\(count) results")
        let byDistance = preferDistance
        let sortTitle = byDistance ? (location.usingDefaultLocation ? String(localized: "From \(LocationManager.defaultZipCode)") : String(localized: "Distance")) : String(localized: "By city")
        let sortValue = byDistance ? (location.usingDefaultLocation ? String(localized: "By distance from \(LocationManager.defaultZipCode)") : String(localized: "By distance")) : String(localized: "By city")
        return HStack(spacing: 16) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 4) {
                    Text(results).fontWeight(.semibold)
                    Text("· Offline").foregroundStyle(CareFinderTheme.secondaryText)
                }
                VStack(alignment: .leading, spacing: 0) {
                    Text(results).fontWeight(.semibold)
                    Text("Offline").foregroundStyle(CareFinderTheme.secondaryText)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            .frame(minHeight: 44)
            .accessibilityElement(children: .ignore)
            .accessibilityAddTraits(.isStaticText)
            .accessibilityLabel("Offline directory · \(results)")
            Spacer(minLength: 0)

            Menu {
                Picker("Sort results", selection: Binding(
                    get: { byDistance },
                    set: { newValue in
                        preferDistance = newValue
                        if newValue {
                            location.request()
                            showLocationStatus = CareFinderApp.offlineTest ||
                                location.status == .denied || location.status == .restricted
                        }
                    }
                )) {
                    Text("By city").tag(false)
                    Text("By distance").tag(true)
                }
                if byDistance { Text(location.message) }
            } label: {
                Label(sortTitle, systemImage: "arrow.up.arrow.down")
                    .frame(minWidth: 44, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .accessibilityLabel("Sort results")
            .accessibilityValue(sortValue)

            if !showsBoth {
                Button {
                    showMap.toggle()
                } label: {
                    Label(showMap ? String(localized: "List") : String(localized: "Map"), systemImage: showMap ? "list.bullet" : "map")
                        .frame(minWidth: 44, minHeight: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityLabel(showMap ? String(localized: "List") : String(localized: "Map"))
                .accessibilityHint(showMap ? String(localized: "Show results in a list") : String(localized: "Show results on the map"))
            }
        }
        .labelStyle(DirectoryControlLabelStyle(compact: typeSize >= .xxLarge))
        .font(.subheadline)
        .padding(.horizontal, 20)
        .padding(.vertical, 4)
    }

    private func directory(_ results: [Facility]) -> some View {
        GeometryReader { size in
            let list = FacilityListView(
                facilities: results,
                location: preferDistance ? location.location : nil,
                distanceOriginLabel: location.usingDefaultLocation ? LocationManager.defaultZipCode : nil,
                selected: $selected
            )
            let map = FacilityMapView(
                facilities: results,
                showsUserLocation: location.authorized,
                liveLocation: location.liveLocation,
                selected: $selected,
                listIsVisible: showsBoth
            )
            if #available(iOS 27.1, *), showsBoth, !size.reservedRegions(kind: .division).isEmpty {
                ArrangementView { map } secondary: { list }
                    .arrangementViewStyle(.split)
            } else {
                HStack(spacing: 0) {
                    if showsBoth || showMap { map }
                    if showsBoth { Divider() }
                    if showsBoth || !showMap {
                        list.frame(width: showsBoth ? min(400, size.size.width * 0.46) : size.size.width)
                    }
                }
            }
        }
    }
}

private struct DirectoryControlLabelStyle: LabelStyle {
    let compact: Bool

    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 5) {
            configuration.icon
            if !compact { configuration.title }
        }
    }
}

private struct ServiceFilter: View {
    @Binding var category: ServiceType?
    @Binding var favoritesOnly: Bool
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        ScrollViewReader { proxy in
            HStack(spacing: 0) {
                Button {
                    favoritesOnly.toggle()
                } label: {
                    Label("Favorites", systemImage: favoritesOnly ? "star.fill" : "star")
                        .labelStyle(.iconOnly)
                        .frame(minWidth: 48, minHeight: 48)
                        .contentShape(Rectangle())
                }
                .accessibilityAddTraits(favoritesOnly ? .isSelected : [])
                .accessibilityHint("Filter by favorite facilities")
                .padding(.leading, 6)
                Divider().frame(height: 24)
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 16) {
                        filter(nil)
                        ForEach(ServiceType.allCases) { filter($0) }
                    }
                    .padding(.horizontal, 16)
                }
            }
            .clipped()
            .overlay(alignment: .bottom) { Divider() }
            .sensoryFeedback(.selection, trigger: category)
            .onChange(of: category) { _, value in
                withAnimation(reduceMotion ? nil : .snappy) {
                    proxy.scrollTo(value?.id ?? "all", anchor: .center)
                }
            }
        }
    }

    private func filter(_ service: ServiceType?) -> some View {
        let isSelected = service == category
        return Button {
            category = service
        } label: {
            Text(service?.title ?? String(localized: "All"))
                .font(.body.weight(isSelected ? .semibold : .medium))
                .foregroundStyle(isSelected ? CareFinderTheme.interactiveTint : CareFinderTheme.secondaryText)
                .frame(minWidth: 44, minHeight: 48)
                .overlay(alignment: .bottom) {
                    if isSelected {
                        Capsule().fill(CareFinderTheme.interactiveTint).frame(height: 3)
                    }
                }
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(isSelected ? .isSelected : [])
        .id(service?.id ?? "all")
    }
}

struct DirectoryInfoSheet: View {
    let count: Int
    var latestUpdated: Date? = nil
    @Environment(\.modelContext) private var context
    @Environment(\.dismiss) private var dismiss
    @AppStorage(FacilityDataService.syncKey) private var lastSync = 0.0
    @AppStorage(FacilityDataService.reviewedKey) private var lastReviewed = 0.0
    @State private var refreshing = false
    @State private var message: String?

    private var reviewedDate: Date? {
        if lastReviewed > 0 { return Date(timeIntervalSince1970: lastReviewed) }
        return latestUpdated
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("Kern County directory") {
                    Label {
                        Text("\(count) listings available offline")
                    } icon: {
                        Image(systemName: "externaldrive.fill").foregroundStyle(CareFinderTheme.accentGreen)
                    }
                    Text("You can search and read listings offline. Maps and directions may need an internet connection.")
                    if let reviewedDate {
                        Text("Directory reviewed \(reviewedDate.formatted(date: .long, time: .omitted)).")
                    }
                    if lastSync > 0 {
                        Text("Last checked \(Date(timeIntervalSince1970: lastSync).formatted()).")
                    }
                    Button(refreshing ? String(localized: "Refreshing…") : String(localized: "Refresh Directory")) {
                        refreshing = true
                        Task { @MainActor in
                            defer { refreshing = false }
                            do {
                                switch try await FacilityDataService.refresh(context: context) {
                                case .updated(let updatedCount, _):
                                    message = String(localized: "Directory updated with \(updatedCount) listings.")
                                case .upToDate:
                                    message = String(localized: "Directory is already up to date.")
                                }
                            } catch { message = error.localizedDescription }
                        }
                    }.disabled(refreshing)
                    if let message { Text(message).accessibilityLabel(message) }
                }
                Section("Privacy") {
                    Text("Favorites stay on this device. Sharing includes only the facility’s name, phone number, address and a directions link.")
                    Text("Searches stay on this device. Care Finder doesn’t save your searches, location or health information.")
                    Text("Sharing your location is optional. Without it, Care Finder starts around \(LocationManager.defaultZipCode) and sorts distances from there.")
                    Text("Apple Maps handles directions. Calls go through your phone carrier.")
                }
                Section("Before you go") {
                    Text("Call to check hours, services, who can visit and whether you need an appointment. Map pins are approximate, so ask which entrance to use.")
                }
            }.navigationTitle("Directory status")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }.tint(CareFinderTheme.interactiveTint)
    }
}

#Preview { MainTabView().modelContainer(for: Facility.self, inMemory: true) }
