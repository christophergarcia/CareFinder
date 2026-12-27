# Repository Guidelines

## Project Structure & Module Organization

`App/` owns application startup and SwiftData seeding. `Models/Facility.swift` defines persistent records, service categories, validation, search, and distance sorting. `Services/` contains bundle loading, static HTTPS directory refresh, and optional location access. Keep SwiftUI screens in `Views/`, bundled data in `Resources/`, and XCTest cases in `Tests/`. `Scripts/VerifyCore.swift` provides a native macOS smoke harness, `Scripts/build_directory_feed.py` keeps `Website/directory/v1.json` in sync with `Resources/kern_facilities_seed.json`, and `Scripts/check_directory_drift.py` (scheduled via `Scripts/systemd/carefinder-drift.timer` on `cmgarcia.com`) monitors upstream CHHS datasets and logs results to OpenObserve.

## Build, Test, and Development Commands

Open `CareFinder.xcodeproj` and select the shared CareFinder scheme. Build for iOS 17 or later using Xcode 15.3 or later:

```sh
xcodebuild -scheme CareFinder -destination 'generic/platform=iOS Simulator' CODE_SIGNING_ALLOWED=NO build
Scripts/verify.sh --push
```

Boot one iPhone Simulator or pass its UDID after `--push`. Read README.md for command-line developer directory configuration and sandbox limitations.

## Coding Style & Naming Conventions

Use four-space indentation, UpperCamelCase types, and lowerCamelCase properties and methods. Match filenames to their primary type. Use native Apple frameworks only. Prefer iOS 17 Map(position:) and Marker APIs. Keep observable UI state on the main actor and explicitly bridge location delegate callbacks. Swift compiler warnings are treated as errors.

## Testing Guidelines

Every app build runs `Scripts/check-core.sh --quick` on the Mac. Keep this step deterministic and independent of the app build. Use `Scripts/check-core.sh --fuzz` to replay the full seeded checks independently.

For each push, run `Scripts/verify.sh --push` for the full host suite and Simulator unit, UI and accessibility tests, plus `python Scripts/check_web.py --push` for the product page. Keep fast scrolling in both UI checks. For releases, run `Scripts/verify.sh --full && python Scripts/check_web.py --full` to enforce the native and browser performance limits as well. The commands without flags run the local smoke checks.

Use XCTest with descriptive `test…` method names. Cover decoding failures, category/search intersections, distance ordering, repeat seeding, and cache preservation. No coverage percentage is mandated. Keep seed identifiers stable when adding fixtures. Coordinate bounds are sanity checks; verify actual facility entrances separately. Compile previews after UI changes and check large text, denied location access, and airplane mode on a simulator or device.

## Commit & Pull Request Guidelines

No existing Git history establishes a commit convention. Use short imperative subjects describing one change. Include behavior changes, validation results, known limitations, and linked issues in pull requests. Add screenshots for UI changes and cite authoritative sources when editing facility data.

## Privacy & Data Integrity

Never store health information, search history, or user coordinates. Preserve offline data when refresh fails. Keep `Website/directory/v1.json` generated from `Resources/kern_facilities_seed.json` via `Scripts/build_directory_feed.py` and review upstream CHHS drift before publishing updates. Document uncertain hours, walk-in policies, and approximate pins honestly.
