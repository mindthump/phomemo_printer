import SwiftUI
import UniformTypeIdentifiers

// Share sheet entry: loads the shared image or text, then shows the app's own
// screen (preview + Print) inside the share sheet. Prints from here directly,
// so no App Group is needed to hand data to the main app.
final class ShareViewController: UIViewController {
    override func viewDidLoad() {
        super.viewDidLoad()
        let providers = (extensionContext?.inputItems as? [NSExtensionItem] ?? [])
            .flatMap { $0.attachments ?? [] }
        Task { @MainActor in
            var text = "", image: UIImage?
            if let p = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.image.identifier) }) {
                image = await Self.loadImage(p)
            } else if let p = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) }) {
                text = (try? await p.loadItem(forTypeIdentifier: UTType.plainText.identifier)) as? String ?? ""
            } else if let p = providers.first(where: { $0.hasItemConformingToTypeIdentifier(UTType.url.identifier) }) {
                text = ((try? await p.loadItem(forTypeIdentifier: UTType.url.identifier)) as? URL)?.absoluteString ?? ""
            }
            show(ContentView(text: text, image: image) { [weak self] in
                self?.extensionContext?.completeRequest(returningItems: nil)
            })
        }
    }

    private func show(_ view: ContentView) {
        let host = UIHostingController(rootView: view)
        addChild(host)
        host.view.frame = self.view.bounds
        host.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        self.view.addSubview(host.view)
        host.didMove(toParent: self)
    }

    /// Photos hands over a file URL, other apps a UIImage or raw Data.
    private static func loadImage(_ p: NSItemProvider) async -> UIImage? {
        switch try? await p.loadItem(forTypeIdentifier: UTType.image.identifier) {
        case let url as URL: return downsampled(url)
        case let image as UIImage: return image
        case let data as Data: return UIImage(data: data)
        default: return nil
        }
    }

    /// Share extensions get ~120 MB; a full-size photo decoded at 12 MP would eat
    /// most of that, and the label is only 384 dots wide anyway.
    private static func downsampled(_ url: URL) -> UIImage? {
        guard let src = CGImageSourceCreateWithURL(url as CFURL, nil),
              let cg = CGImageSourceCreateThumbnailAtIndex(src, 0, [
                  kCGImageSourceCreateThumbnailFromImageAlways: true,
                  kCGImageSourceCreateThumbnailWithTransform: true,  // applies EXIF orientation
                  kCGImageSourceThumbnailMaxPixelSize: 1600,
              ] as CFDictionary)
        else { return nil }
        return UIImage(cgImage: cg)
    }
}
