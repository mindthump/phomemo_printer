import AppIntents

// The Shortcuts action and Siri phrases. App target only (excluded from the
// Share extension in the project file).

enum PrintStyle: String, AppEnum {
    case banner, text
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Print style"
    static let caseDisplayRepresentations: [PrintStyle: DisplayRepresentation] = [
        .banner: "Banner", .text: "Text",
    ]
}

@MainActor private let intentPrinter = Printer()  // outlives perform() so the print can finish

struct PrintLabelIntent: AppIntent {
    static let title: LocalizedStringResource = "Print a Label on M02"
    static let description = IntentDescription(
        "Prints text or a sideways banner on the Phomemo M02.",
        searchKeywords: ["M02", "Phomemo", "label", "banner", "sticker", "print"]
    )
    // Opens the app: CoreBluetooth and a long banner print need it in the foreground.
    static let openAppWhenRun = true

    @Parameter(title: "Text", requestValueDialog: "What should I print?")
    var text: String

    @Parameter(title: "Style", default: .banner)
    var style: PrintStyle

    static var parameterSummary: some ParameterSummary {
        Summary("Print \(\.$text) as \(\.$style)")
    }

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        let bitmap = style == .banner ? renderBanner(text, mono: false) : renderText(text, mono: false, size: .medium)
        // Return right away: Siri gives up ("Something went wrong") if we wait for
        // a long print. The app is open, and the shared printer finishes the job.
        guard !intentPrinter.busy else { return .result(dialog: "The printer is busy. Try again in a moment.") }
        intentPrinter.print(encodeRaster(bitmap))
        return .result(dialog: "Printing on the M02.")
    }
}

struct M02Shortcuts: AppShortcutsProvider {
    static var appShortcuts: [AppShortcut] {
        AppShortcut(
            intent: PrintLabelIntent(),
            phrases: [
                "Print a banner with \(.applicationName)",
                "Print a label with \(.applicationName)",
                "\(.applicationName) print",
            ],
            shortTitle: "Print a Label on M02",
            systemImageName: "printer"
        )
    }
}
