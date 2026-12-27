import Foundation
import SwiftData

enum DirectoryError: LocalizedError {
    case missingSeed, invalidData, notConfigured, server
    var errorDescription: String? {
        switch self {
        case .missingSeed: return String(localized: "The bundled directory could not be found.")
        case .invalidData: return String(localized: "The directory contains invalid records. Cached data is unchanged.")
        case .notConfigured: return String(localized: "Remote refresh is not configured yet. The bundled directory remains available offline.")
        case .server: return String(localized: "The directory server could not complete the refresh. Cached data is unchanged.")
        }
    }
}

struct DirectoryFeed: Codable, Sendable {
    static let supportedSchemaVersion = 1
    let schemaVersion: Int
    let reviewedAt: Date
    let facilities: [FacilityRecord]
}

enum RefreshResult: Equatable, Sendable {
    case updated(count: Int, reviewedAt: Date)
    case upToDate(reviewedAt: Date?)
}

@MainActor enum FacilityDataService {
    static let feedURL = URL(string: "https://cmgarcia.com/carefinder/directory/v1.json")
    static let syncKey = "directory.lastSyncedDate"
    static let reviewedKey = "directory.reviewedDate"
    static let etagKey = "directory.feedETag"

    static func decode(_ data: Data) throws -> [FacilityRecord] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let records = try decoder.decode([FacilityRecord].self, from: data)
        try validateRecords(records)
        return records
    }

    static func decodeFeed(_ data: Data) throws -> DirectoryFeed {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let feed = try decoder.decode(DirectoryFeed.self, from: data)
        guard feed.schemaVersion == DirectoryFeed.supportedSchemaVersion else {
            throw DirectoryError.invalidData
        }
        try validateRecords(feed.facilities)
        return feed
    }

    private static func validateRecords(_ records: [FacilityRecord]) throws {
        guard !records.isEmpty, Set(records.map(\.id)).count == records.count else {
            throw DirectoryError.invalidData
        }
        try records.forEach { try $0.validate() }
    }

    static func loadSeed(bundle: Bundle = .main) throws -> [FacilityRecord] {
        guard let url = bundle.url(forResource: "kern_facilities_seed", withExtension: "json") else {
            throw DirectoryError.missingSeed
        }
        return try decode(Data(contentsOf: url))
    }

    static func seedIfEmpty(context: ModelContext, records provided: [FacilityRecord]? = nil) throws {
        let records = try provided ?? loadSeed()
        let existing = try context.fetch(FetchDescriptor<Facility>())
        let byID = Dictionary(uniqueKeysWithValues: existing.map { ($0.id, $0) })
        var changed = false
        do {
            for record in records {
                if let facility = byID[record.id] {
                    if record.lastUpdated > facility.lastUpdated {
                        facility.update(from: record)
                        changed = true
                    }
                } else {
                    context.insert(Facility(record: record))
                    changed = true
                }
            }
            if changed { try context.save() }
        } catch { context.rollback(); throw error }
    }

    @discardableResult
    static func refresh(
        context: ModelContext,
        feedURL url: URL? = FacilityDataService.feedURL,
        session: URLSession = .shared,
        defaults: UserDefaults = .standard
    ) async throws -> RefreshResult {
        guard let url, url.scheme?.lowercased() == "https" else {
            throw DirectoryError.notConfigured
        }
        try Task.checkCancellation()
        let existingCount = try context.fetchCount(FetchDescriptor<Facility>())
        var request = URLRequest(url: url)
        request.timeoutInterval = 25
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if existingCount > 0, let etag = defaults.string(forKey: etagKey), !etag.isEmpty {
            request.setValue(etag, forHTTPHeaderField: "If-None-Match")
        }

        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw DirectoryError.server }

        if http.statusCode == 304 {
            guard existingCount > 0 else { throw DirectoryError.server }
            defaults.set(Date().timeIntervalSince1970, forKey: syncKey)
            let reviewed = defaults.double(forKey: reviewedKey)
            return .upToDate(reviewedAt: reviewed > 0 ? Date(timeIntervalSince1970: reviewed) : nil)
        }

        guard (200...299).contains(http.statusCode) else { throw DirectoryError.server }
        let feed: DirectoryFeed
        do {
            feed = try decodeFeed(data)
        } catch {
            throw DirectoryError.invalidData
        }

        try Task.checkCancellation()
        let existing = try context.fetch(FetchDescriptor<Facility>())
        // An older published snapshot cannot establish closures for newer bundled listings.
        guard !existing.contains(where: { $0.lastUpdated > feed.reviewedAt }) else {
            throw DirectoryError.invalidData
        }
        let byID = Dictionary(uniqueKeysWithValues: existing.map { ($0.id, $0) })
        let incomingIDs = Set(feed.facilities.map(\.id))

        do {
            for record in feed.facilities {
                if let facility = byID[record.id] {
                    if record.lastUpdated >= facility.lastUpdated {
                        facility.update(from: record)
                    }
                } else {
                    context.insert(Facility(record: record))
                }
            }
            for facility in existing where !incomingIDs.contains(facility.id) {
                context.delete(facility)
            }
            try context.save()
            if let etag = http.value(forHTTPHeaderField: "ETag"), !etag.isEmpty {
                defaults.set(etag, forKey: etagKey)
            } else {
                defaults.removeObject(forKey: etagKey)
            }
            defaults.set(feed.reviewedAt.timeIntervalSince1970, forKey: reviewedKey)
            defaults.set(Date().timeIntervalSince1970, forKey: syncKey)
            return .updated(count: feed.facilities.count, reviewedAt: feed.reviewedAt)
        } catch {
            context.rollback()
            throw error
        }
    }
}
