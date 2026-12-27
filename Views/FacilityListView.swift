import SwiftUI
import CoreLocation

struct FacilityListView: View {
    let facilities: [Facility]
    let location: CLLocation?
    var distanceOriginLabel: String? = nil
    @Binding var selected: Facility?

    var body: some View {
        List(facilities) { facility in
            Button { selected = facility } label: {
                FacilityRow(facility: facility, location: location, distanceOriginLabel: distanceOriginLabel)
            }
            .buttonStyle(.plain)
            .listRowInsets(EdgeInsets(top: 14, leading: 20, bottom: 14, trailing: 20))
            .alignmentGuide(.listRowSeparatorLeading) { _ in 0 }
        }
        .listStyle(.plain)
        .scrollDismissesKeyboard(.interactively)
    }
}

private struct FacilityRow: View {
    let facility: Facility
    let location: CLLocation?
    let distanceOriginLabel: String?
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        let services = ServiceSummary(facility.serviceTypes)
        let distance = location.map { facility.miles(from: $0) }
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 5) {
                HStack {
                    if facility.isFavorite {
                        Image(systemName: "star.fill")
                            .foregroundStyle(CareFinderTheme.interactiveTint)
                            .accessibilityHidden(true)
                    }
                    ServiceLine(summary: services)
                }
                Text(facility.name)
                    .font(.headline)
                    .foregroundStyle(.primary)
                Text("\(facility.city) · \(facility.zipCode)")
                    .font(.subheadline)
                    .foregroundStyle(CareFinderTheme.secondaryText)
                if let distance, typeSize.isAccessibilitySize {
                    mileage(distance)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if let distance, !typeSize.isAccessibilitySize {
                mileage(distance)
            } else if !typeSize.isAccessibilitySize {
                Image(systemName: "chevron.forward")
                    .font(.footnote.bold())
                    .foregroundStyle(.tertiary)
            }
        }
        .multilineTextAlignment(.leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("\(facility.name), \(services.title), \(facility.city), \(facility.zipCode)")
        .accessibilityValue(distance.map {
            if let origin = distanceOriginLabel {
                return String(format: String(localized: "%.1f miles from %@, straight-line"), $0, origin)
            }
            return String(format: String(localized: "%.1f miles away, straight-line"), $0)
        } ?? "")
        .accessibilityHint(facility.isFavorite ? String(localized: "Favorite. Shows facility details") : String(localized: "Shows facility details"))
    }

    private func mileage(_ distance: Double) -> some View {
        Text("≈ \(distance, specifier: "%.1f") mi")
            .font(.subheadline.weight(.medium).monospacedDigit())
            .foregroundStyle(CareFinderTheme.secondaryText)
            .fixedSize(horizontal: true, vertical: false)
    }
}

struct ServiceLine: View {
    let summary: ServiceSummary
    @Environment(\.dynamicTypeSize) private var typeSize

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            if !typeSize.isAccessibilitySize {
                Image(systemName: summary.primary?.symbolName ?? "cross.fill")
                    .accessibilityHidden(true)
            }
            Text(summary.title)
        }
        .font(.subheadline.weight(.medium))
        .foregroundStyle(summary.primary == .crisis ? CareFinderTheme.crisisTint : CareFinderTheme.accentGreen)
    }
}

#Preview { FacilityListView(facilities: [], location: nil, selected: .constant(nil)) }
