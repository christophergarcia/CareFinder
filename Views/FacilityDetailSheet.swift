import SwiftUI

struct FacilityDetailSheet: View {
    let facility: Facility
    @Environment(\.modelContext) private var context
    @State private var saveFailed = false
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    VStack(alignment: .leading, spacing: 8) {
                        ServiceLine(summary: ServiceSummary(facility.serviceTypes))
                        Text(facility.name)
                            .font(.system(.title, design: .rounded, weight: .bold))
                            .accessibilityAddTraits(.isHeader)
                        Text("\(facility.address)\n\(facility.city), CA \(facility.zipCode)")
                            .foregroundStyle(CareFinderTheme.secondaryText)
                            .textSelection(.enabled)
                    }

                    ViewThatFits(in: .horizontal) {
                        HStack(spacing: 10) {
                            // The two labels can fit together even when the number needs more than half the row.
                            callButton.fixedSize(horizontal: true, vertical: false)
                            directionsButton
                        }
                        VStack(spacing: 10) {
                            callButton
                            directionsButton
                        }
                    }
                    .font(.subheadline.weight(.semibold))
                    .buttonBorderShape(.roundedRectangle(radius: 14))

                    Divider()
                    VStack(alignment: .leading, spacing: 16) {
                        Label {
                            Text(Bundle.main.localizedString(forKey: facility.hours, value: nil, table: nil))
                        } icon: {
                            Image(systemName: "clock").foregroundStyle(CareFinderTheme.accentGreen)
                        }
                        Label {
                            Text(facility.acceptsWalkIns ? String(localized: "Walk-ins accepted · call to confirm") : String(localized: "Walk-in availability unconfirmed · call first"))
                        } icon: {
                            Image(systemName: "figure.walk").foregroundStyle(CareFinderTheme.accentGreen)
                        }
                    }
                    Divider()

                    VStack(alignment: .leading, spacing: 8) {
                        Text("Before you go").font(.headline).accessibilityAddTraits(.isHeader)
                        if !facility.notes.isEmpty { Text(Bundle.main.localizedString(forKey: facility.notes, value: nil, table: nil)) }
                        Text("Record updated \(facility.lastUpdated.formatted(date: .abbreviated, time: .omitted)). Confirm suite or building entrance before travel.")
                            .font(.footnote)
                            .foregroundStyle(CareFinderTheme.secondaryText)
                            .padding(.top, 4)
                    }
                }
                .frame(maxWidth: 540, alignment: .leading)
                .padding(20)
            }
            .alert("Couldn’t update favorites", isPresented: $saveFailed) {
                Button("OK", role: .cancel) {}
            }
            .navigationTitle("Facility details")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItemGroup(placement: .topBarLeading) {
                    Button {
                        facility.isFavorite.toggle()
                        do {
                            try context.save()
                        } catch {
                            context.rollback()
                            saveFailed = true
                        }
                    } label: {
                        Label(facility.isFavorite ? String(localized: "Remove from favorites") : String(localized: "Add to favorites"),
                              systemImage: facility.isFavorite ? "star.fill" : "star")
                    }
                    ShareLink(item: facility.shareText, preview: SharePreview(facility.name)) {
                        Label("Share facility", systemImage: "square.and.arrow.up")
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") { dismiss() }
                }
            }
        }
        .tint(CareFinderTheme.interactiveTint)
    }

    private var callButton: some View {
        CallButton(name: facility.name, number: facility.phone, url: facility.callURL) {
            Label(facility.phone, systemImage: "phone.fill")
                .lineLimit(1)
                .minimumScaleFactor(0.5)
                .frame(maxWidth: .infinity, minHeight: 34)
        }
        .buttonStyle(.borderedProminent)
        .tint(CareFinderTheme.greenFill)
    }

    private var directionsButton: some View {
        Button {
            if let url = facility.directionsURL { openURL(url) }
        } label: {
            Label("Directions", systemImage: "arrow.triangle.turn.up.right.diamond.fill")
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, minHeight: 34)
        }
        .buttonStyle(.bordered)
    }
}

#Preview {
    if let records = try? FacilityDataService.loadSeed(), let record = records.first {
        FacilityDetailSheet(facility: Facility(record: record))
    } else {
        Text("Preview seed unavailable")
    }
}
