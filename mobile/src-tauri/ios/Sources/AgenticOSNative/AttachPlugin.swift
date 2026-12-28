import Foundation
import ImageIO
import PhotosUI
import Tauri
import UIKit
import UniformTypeIdentifiers

struct AttachArgs: Decodable {
  /// `camera`, `photos` or `files`: the tile the person tapped in the
  /// console's sheet.
  let source: String?
}

/// How many photos and files one pick may bring.
private let maxPicked = 10
/// Opens Apple's camera, photo picker or Files. The app receives only the
/// items selected in the picker, so Photos needs no library permission.
class AttachPlugin: Plugin, PHPickerViewControllerDelegate, UIImagePickerControllerDelegate,
  UINavigationControllerDelegate, UIDocumentPickerDelegate, UISheetPresentationControllerDelegate
{
  /// The pick waiting for the person; one at a time.
  private var pending: Invoke?

  private var presenter: UIViewController? {
    var top = manager.viewController
    while let shown = top?.presentedViewController { top = shown }
    return top
  }

  @objc public func openSheet(_ invoke: Invoke) throws {
    let args = try invoke.parseArgs(AttachArgs.self)
    DispatchQueue.main.async {
      guard self.pending == nil, let presenter = self.presenter else {
        invoke.reject("The attachment picker is unavailable.")
        return
      }
      self.pending = invoke
      switch args.source {
      case "camera":
        guard UIImagePickerController.isSourceTypeAvailable(.camera) else {
          self.pending = nil
          invoke.reject("The camera is unavailable.")
          return
        }
        let camera = UIImagePickerController()
        camera.sourceType = .camera
        camera.delegate = self
        presenter.present(camera, animated: true)
      case "files":
        let files = UIDocumentPickerViewController(forOpeningContentTypes: [.item], asCopy: true)
        files.allowsMultipleSelection = true
        files.delegate = self
        self.showBrowser(files, from: presenter)
      default:
        var configuration = PHPickerConfiguration()
        configuration.selectionLimit = maxPicked
        configuration.filter = .any(of: [.images, .videos])
        // Prefer compatible representations. A provider can still return the original.
        configuration.preferredAssetRepresentationMode = .compatible
        let picker = PHPickerViewController(configuration: configuration)
        picker.delegate = self
        self.showBrowser(picker, from: presenter)
      }
    }
  }

  /// Preview a few rows without granting the app access to the library.
  private func showBrowser(_ browser: UIViewController, from presenter: UIViewController) {
    if browser is UIDocumentPickerViewController {
      // Files draws its content in a separate process. Match the scene, before
      // the console's window override, and let Files paint its own background.
      browser.overrideUserInterfaceStyle =
        presenter.view.window?.windowScene?.traitCollection.userInterfaceStyle ?? .unspecified
    } else {
      browser.overrideUserInterfaceStyle = presenter.traitCollection.userInterfaceStyle
    }
    browser.modalPresentationStyle = .pageSheet
    if let sheet = browser.sheetPresentationController {
      sheet.detents = [.medium(), .large()]
      sheet.prefersGrabberVisible = true
      sheet.prefersScrollingExpandsWhenScrolledToEdge = false
      sheet.delegate = self
    }
    presenter.present(browser, animated: true)
  }

  func presentationControllerDidDismiss(_ presentationController: UIPresentationController) {
    // A downward swipe can dismiss the sheet without pressing Cancel.
    answer(SharedContent())
  }

  private func answer(_ content: SharedContent) {
    pending?.resolve(content)
    pending = nil
  }

  // MARK: The photo picker

  func picker(_ picker: PHPickerViewController, didFinishPicking results: [PHPickerResult]) {
    picker.presentationController?.delegate = nil
    picker.dismiss(animated: true)
    let group = DispatchGroup()
    let lock = NSLock()
    var picked = Array(repeating: SharedContent(), count: results.count)
    for (index, result) in results.enumerated() {
      let provider = result.itemProvider
      let isMovie = provider.hasItemConformingToTypeIdentifier(UTType.movie.identifier)
      let type = isMovie ? UTType.movie : UTType.image
      let suggestedName = provider.suggestedName
      group.enter()
      provider.loadFileRepresentation(forTypeIdentifier: type.identifier) { url, _ in
        defer { group.leave() }
        var item = SharedContent()
        let name = suggestedName ?? "photo-\(index + 1)"
        // The temporary file is gone when the provider's callback returns.
        if let url, isMovie {
          let suffix = url.pathExtension
          let filename = suffix.isEmpty || name.lowercased().hasSuffix(".\(suffix.lowercased())")
            ? name : "\(name).\(suffix)"
          item.add(url, name: filename)
        } else if let url {
          Self.addPhoto(url, suggestedName: name, to: &item)
        } else {
          item.refused.append(name)
        }
        lock.lock()
        defer { lock.unlock() }
        picked[index] = item
      }
    }
    group.notify(queue: .main) {
      self.answer(SharedContent(files: picked.flatMap(\.files), refused: picked.flatMap(\.refused)))
    }
  }

  private static func addPhoto(
    _ url: URL, suggestedName: String, to content: inout SharedContent // codespell:ignore inout
  ) {
    let name = suggestedName as NSString
    let stem = UTType(filenameExtension: name.pathExtension)?.conforms(to: .image) == true
      ? name.deletingPathExtension : suggestedName
    guard let source = CGImageSourceCreateWithURL(url as CFURL, nil),
      let format = CGImageSourceGetType(source),
      let type = UTType(format as String)
    else {
      content.refused.append(suggestedName)
      return
    }

    // Keep originals for the console's inline formats and use JPEG for HEIC
    // and other Photos formats that the console or the model cannot display.
    if [.jpeg, .png, .gif, .webP].contains(type) {
      let suffix = type.preferredFilenameExtension ?? url.pathExtension
      content.add(url, name: "\(stem).\(suffix)", type: type)
      return
    }
    let options: [CFString: Any] = [
      kCGImageSourceCreateThumbnailFromImageAlways: true,
      kCGImageSourceCreateThumbnailWithTransform: true,
      kCGImageSourceThumbnailMaxPixelSize: 4096,
    ]
    guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary),
      let jpeg = UIImage(cgImage: image).jpegData(compressionQuality: 0.9)
    else {
      content.refused.append(suggestedName)
      return
    }
    content.add(jpeg, name: "\(stem).jpg", type: .jpeg)
  }

  // MARK: The camera

  func imagePickerController(
    _ picker: UIImagePickerController,
    didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
  ) {
    picker.dismiss(animated: true)
    var taken = SharedContent()
    if let photo = info[.originalImage] as? UIImage, let jpeg = photo.jpegData(compressionQuality: 0.85) {
      taken.add(jpeg, name: "photo-\(Self.stamp()).jpg", type: .jpeg)
    } else {
      pending?.reject("The camera returned no photo.")
      pending = nil
      return
    }
    answer(taken)
  }

  func imagePickerControllerDidCancel(_ picker: UIImagePickerController) {
    picker.dismiss(animated: true)
    answer(SharedContent())
  }

  // MARK: Files

  func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) {
    controller.presentationController?.delegate = nil
    guard let request = pending else { return }
    // Reading and encoding up to ten local copies can block the keyboard for several frames.
    DispatchQueue.global(qos: .userInitiated).async {
      let content = Self.readDocuments(urls)
      DispatchQueue.main.async {
        guard self.pending === request else { return }
        self.answer(content)
      }
    }
  }

  private static func readDocuments(_ urls: [URL]) -> SharedContent {
    var picked = SharedContent()
    for url in urls.prefix(maxPicked) { picked.add(url) }
    for url in urls.dropFirst(maxPicked) { picked.refused.append(url.lastPathComponent) }
    return picked
  }

  func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) {
    answer(SharedContent())
  }

  private static func stamp() -> String {
    let format = DateFormatter()
    format.dateFormat = "yyyyMMdd-HHmmss"
    return format.string(from: Date())
  }
}

@_cdecl("init_plugin_attach")
func initAttachPlugin() -> Plugin {
  AttachPlugin()
}
