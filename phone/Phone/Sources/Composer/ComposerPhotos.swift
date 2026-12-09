// The photos waiting in a composer (docs/design/phone-composer.md, "Photos"): picked from the library
// (`PhotosPicker`, which needs no permission) or taken with the camera, each made ready to send at once
// (`PhotoEncoder`: 2048 pixels, a JPEG without its metadata) so that what the thumbnail shows is what goes. At most
// four (decision:task:2026-12-08/1amcsr/bmrgej). The host (the sheet, the reply box) owns one and passes its photos
// to the send.
import PhotosUI
import SwiftUI

/// A photo ready to send, with the small image its thumbnail draws.
struct ComposerPhoto: Identifiable, Equatable {
  let id = UUID()
  let jpeg: Data
  let image: UIImage
}

/// Where + takes a photo from.
enum ComposerSource: Identifiable {
  case library, camera
  var id: Self { self }
}

@MainActor
final class ComposerPhotos: ObservableObject {
  @Published private(set) var photos: [ComposerPhoto] = []
  /// Why a photo was not added (it couldn't be read); cleared by the next add.
  @Published private(set) var problem: String?
  /// Photos are being made ready: Send waits.
  @Published private(set) var adding = false
  /// The library's picks, which `add(_:)` takes in.
  @Published var picked: [PhotosPickerItem] = []

  init(jpegs: [Data] = []) {
    photos = jpegs.compactMap(Self.photo)
  }

  /// How many more fit.
  var room: Int { max(0, PhotoRules.limit - photos.count) }
  var jpegs: [Data] { photos.map(\.jpeg) }

  /// The library's picks made ready and added, as many as there is room for.
  func addPicked() async {
    let items = picked
    picked = []
    guard !items.isEmpty else { return }
    await adding {
      var made: [Data?] = []
      for item in items.prefix(self.room) {
        made.append(try? await item.loadTransferable(type: Data.self))
      }
      return made
    }
  }

  /// The camera's photo made ready and added.
  func add(camera image: UIImage) async {
    await adding { [image.jpegData(compressionQuality: 1)] }
  }

  /// After a send: the composer is empty again.
  func removeAll() {
    photos = []
    problem = nil
  }

  func remove(_ id: UUID) {
    photos.removeAll { $0.id == id }
    problem = nil
  }

  private func adding(_ read: () async -> [Data?]) async {
    adding = true
    defer { adding = false }
    problem = nil
    for data in await read() {
      guard photos.count < PhotoRules.limit else { return }
      let jpeg = await Task.detached(priority: .userInitiated) { data.flatMap(PhotoEncoder.jpeg) }.value
      guard let jpeg, let photo = Self.photo(jpeg) else {
        problem = "A photo couldn't be read; try another."
        continue
      }
      photos.append(photo)
    }
  }

  private static func photo(_ jpeg: Data) -> ComposerPhoto? {
    guard let image = UIImage(data: jpeg) else { return nil }
    let small = image.preparingThumbnail(of: CGSize(width: 264, height: 264))
    return ComposerPhoto(jpeg: jpeg, image: small ?? image)
  }
}

/// The library picker and the camera, shown when + picks one (`source`).
struct ComposerPhotoPickers: ViewModifier {
  @ObservedObject var photos: ComposerPhotos
  @Binding var source: ComposerSource?

  func body(content: Content) -> some View {
    content
      .photosPicker(
        isPresented: Binding(get: { source == .library }, set: { if !$0 { source = nil } }),
        selection: $photos.picked, maxSelectionCount: max(photos.room, 1), matching: .images,
        preferredItemEncoding: .compatible
      )
      .onChange(of: photos.picked) { _, _ in Task { await photos.addPicked() } }
      .fullScreenCover(isPresented: Binding(get: { source == .camera }, set: { if !$0 { source = nil } })) {
        CameraPicker { image in
          source = nil
          if let image { Task { await photos.add(camera: image) } }
        }
        .ignoresSafeArea()
      }
  }
}

/// The system camera; `done` gets the photo, or nil when cancelled.
struct CameraPicker: UIViewControllerRepresentable {
  let done: (UIImage?) -> Void

  static var available: Bool { UIImagePickerController.isSourceTypeAvailable(.camera) }

  func makeUIViewController(context: Context) -> UIImagePickerController {
    let picker = UIImagePickerController()
    picker.sourceType = .camera
    picker.delegate = context.coordinator
    return picker
  }

  func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}

  func makeCoordinator() -> Coordinator { Coordinator(done: done) }

  final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
    let done: (UIImage?) -> Void
    init(done: @escaping (UIImage?) -> Void) { self.done = done }

    func imagePickerController(
      _ picker: UIImagePickerController,
      didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]
    ) {
      done(info[.originalImage] as? UIImage)
    }

    func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { done(nil) }
  }
}
