import AppIntents

// The Shortcuts action and Siri phrases. App target only (excluded from the
// Share extension in the project file).

enum PrintStyle: String, AppEnum {
    case banner, text, landscape
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Print style"
    static let caseDisplayRepresentations: [PrintStyle: DisplayRepresentation] = [
        .banner: "Banner", .text: "Text", .landscape: "Landscape text",
    ]
}

@MainActor private let intentPrinter = Printer()  // outlives perform() so the print can finish

struct PrintLabelIntent: AppIntent {
    static let title: LocalizedStringResource = "Print a Label on M02"
    static let description = IntentDescription(
        "Prints text, landscape (sideways) text, or a sideways banner on the Phomemo M02.",
        searchKeywords: ["M02", "Phomemo", "label", "banner", "sticker", "print"]
    )
    // Opens the app: CoreBluetooth and a long banner print need it in the foreground.
    static let openAppWhenRun = true

    @Parameter(title: "Text", requestValueDialog: "What should I print?")
    var text: String

    @Parameter(title: "Style", default: .banner)
    var style: PrintStyle

    // Font size in dots for Text and Landscape text; a banner always fills the tape.
    @Parameter(title: "Size", default: 22, inclusiveRange: (8, 360))
    var size: Int

    static var parameterSummary: some ParameterSummary {
        Summary("Print \(\.$text) as \(\.$style)") {
            \.$size
        }
    }

    @MainActor
    func perform() async throws -> some IntentResult & ProvidesDialog {
        let bitmap: Bitmap
        var dialog = "Printing on the M02."
        switch style {
        case .banner: bitmap = renderBanner(text, mono: false)
        case .text: bitmap = renderText(text, mono: false, points: CGFloat(size))
        case .landscape:
            let result = renderLandscape(text, mono: false, points: CGFloat(size))
            guard let b = result.bitmap else { return .result(dialog: "\(result.message ?? "Nothing to print.")") }
            bitmap = b
            if result.message != nil { dialog = "Printing on the M02. Some lines didn’t fit across the label and were left out." }
        }
        // Return right away: Siri gives up ("Something went wrong") if we wait for
        // a long print. The app is open, and the shared printer finishes the job.
        guard !intentPrinter.busy else { return .result(dialog: "The printer is busy. Try again in a moment.") }
        intentPrinter.print(encodeRaster(bitmap))
        return .result(dialog: "\(dialog)")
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
