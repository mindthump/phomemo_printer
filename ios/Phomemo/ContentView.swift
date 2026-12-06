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
    @State private var mono = false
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
                    Toggle("Monospace", isOn: $mono)
                    if mode == .text {
                        Picker("Size", selection: $size) {
                            ForEach(TextSize.allCases) { Text($0.rawValue.capitalized) }
                        }
                    }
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
    }

    // shortcut: renders on the main thread on every keystroke; fine for short labels.
    private func render() {
        switch mode {
        case .text: bitmap = text.isEmpty ? nil : renderText(text, mono: mono, size: size)
        case .banner: bitmap = text.trimmingCharacters(in: .whitespaces).isEmpty ? nil : renderBanner(text, mono: mono)
        case .image: bitmap = image.map(renderImage)
        }
    }
}
