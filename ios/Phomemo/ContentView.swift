import PhotosUI
import SwiftUI

enum Mode: String, CaseIterable, Identifiable {
    case text = "Text", banner = "Banner", image = "Image"
    var id: Self { self }
}

struct ContentView: View {
    @StateObject private var printer = Printer()
    @State private var mode: Mode
    @State private var text: String
    @State private var size = TextSize.medium
    @State private var customSize: CGFloat = 60
    @State private var landscape = false
    @State private var markdown = true
    @State private var message: String?  // landscape warning or error
    @State private var mono = false
    @FocusState private var textFocused: Bool
    @State private var photo: PhotosPickerItem?
    @State private var image: UIImage?
    @State private var bitmap: Bitmap?
    private let onClose: (() -> Void)?  // set by the Share extension

    init(text: String = "", image: UIImage? = nil, onClose: (() -> Void)? = nil) {
        _mode = State(initialValue: image != nil ? .image : .text)
        _text = State(initialValue: text)
        _image = State(initialValue: image)
        self.onClose = onClose
    }

    var body: some View {
        NavigationStack {
            Form {
                Picker("Mode", selection: $mode) {
                    ForEach(Mode.allCases) { Text($0.rawValue) }
                }
                .pickerStyle(.segmented)

                if mode == .image {
                    PhotosPicker(image == nil ? "Choose a photo" : "Choose another photo",
                                 selection: $photo, matching: .images)
                } else {
                    TextField(mode == .banner ? "Banner text (emoji welcome)" : "Text to print",
                              text: $text, axis: .vertical)
                        .lineLimit(mode == .banner ? 1...2 : 3...10)
                        .focused($textFocused)
                    Toggle("Monospace", isOn: $mono)
                    if mode == .text {
                        Toggle("Markdown", isOn: $markdown)
                        Toggle("Landscape (sideways)", isOn: $landscape)
                        Picker("Size", selection: $size) {
                            ForEach(TextSize.allCases) { Text($0.rawValue.capitalized) }
                        }
                        if size == .custom {
                            VStack(alignment: .leading) {
                                Text("Font size: \(Int(customSize)) dots")
                                Slider(value: $customSize, in: fontSizeRange, step: 1)
                            }
                        }
                    }
                }

                if let message {
                    Label(message, systemImage: "exclamationmark.triangle")
                        .font(.footnote)
                        .foregroundStyle(bitmap == nil ? Color.red : Color.orange)
                }

                if let bitmap {
                    Section("Preview") {
                        Image(uiImage: bitmap.uiImage)
                            .resizable()
                            .interpolation(.none)
                            .scaledToFit()
                            .frame(maxHeight: 400)
                            .border(.secondary)
                    }
                }

                Section {
                    Button("Print") { if let bitmap { printer.print(encodeRaster(bitmap)) } }
                        .disabled(bitmap == nil || printer.busy)
                    Text(printer.status).font(.footnote).foregroundStyle(.secondary)
                }
            }
            // Return adds a line in this multi-line field, so it can't close the
            // keyboard: a Done button in the navigation bar (a keyboard toolbar
            // doesn't show with third-party keyboards such as SwiftKey), and a
            // drag on the form.
            .scrollDismissesKeyboard(.interactively)
            .toolbar {
                if textFocused {
                    ToolbarItem(placement: .topBarLeading) {
                        Button("Done") { textFocused = false }.bold()
                    }
                }
            }
            .navigationTitle("M02 Print")
            .toolbar {
                if let onClose { Button("Close", action: onClose).disabled(printer.busy) }
            }
        }
        .onAppear { render() }
        .onChange(of: photo) {
            Task {
                image = (try? await photo?.loadTransferable(type: Data.self)).flatMap { UIImage(data: $0) }
                render()
            }
        }
        .onChange(of: mode) { render() }
        .onChange(of: text) { render() }
        .onChange(of: size) { render() }
        .onChange(of: mono) { render() }
        .onChange(of: landscape) { render() }
        .onChange(of: markdown) { render() }
        .onChange(of: customSize) { render() }
    }

    private var points: CGFloat { size.points ?? customSize }

    // shortcut: renders on the main thread on every keystroke; fine for short labels.
    private func render() {
        message = nil
        switch mode {
        case .text where text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty:
            bitmap = nil
        case .text:
            let result = renderText(text, mono: mono, points: points, markdown: markdown, landscape: landscape)
            bitmap = result.bitmap
            message = result.message
        case .banner: bitmap = text.trimmingCharacters(in: .whitespaces).isEmpty ? nil : renderBanner(text, mono: mono)
        case .image: bitmap = image.map(renderImage)
        }
    }
}
