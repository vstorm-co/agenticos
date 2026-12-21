import AVFoundation
import Speech
import Tauri
import UIKit
import WebKit

struct DictationArgs: Decodable {
  let action: String
  let id: UUID
  let pcm: String?
}

/// The composer owns recording, cancellation and the time limit. Speech
/// receives only 16 kHz mono samples, in memory, after the person taps Done.
final class PhoneDictation {
  private var session: UUID?
  private var pending: Invoke?
  private var task: SFSpeechRecognitionTask?
  private var recognizer: SFSpeechRecognizer?
  private var navigation: NSKeyValueObservation?
  private var timeout: DispatchWorkItem?

  func handle(_ args: DictationArgs, invoke: Invoke, webview: WKWebView) {
    if args.action == "cancel" {
      if session == args.id { finish("cancelled") }
      invoke.resolve(["status": "cancelled"])
      return
    }
    guard args.action == "transcribe", session == nil,
      UIApplication.shared.applicationState == .active,
      let pcm = args.pcm, let buffer = Self.audioBuffer(pcm)
    else {
      invoke.resolve(["status": "unavailable"])
      return
    }

    session = args.id
    pending = invoke
    navigation = webview.observe(\.url) { [weak self] _, _ in
      self?.finish("cancelled")
    }
    NotificationCenter.default.addObserver(
      self, selector: #selector(backgrounded), name: UIApplication.didEnterBackgroundNotification,
      object: nil)
    let deadline = DispatchWorkItem { [weak self] in
      if self?.session == args.id { self?.finish("timeout") }
    }
    timeout = deadline
    DispatchQueue.main.asyncAfter(deadline: .now() + 75, execute: deadline)
    SFSpeechRecognizer.requestAuthorization { [weak self] permission in
      DispatchQueue.main.async {
        guard let self, self.session == args.id else { return }
        guard permission == .authorized else { return self.finish("denied") }
        self.transcribe(buffer, id: args.id)
      }
    }
  }

  /// Allow a single audio callback of slack at the recorder's one-minute limit.
  static func audioBuffer(_ pcm: String) -> AVAudioPCMBuffer? {
    guard !pcm.isEmpty, pcm.utf8.count <= 2_650_000,
      let bytes = Data(base64Encoded: pcm), !bytes.isEmpty, bytes.count.isMultiple(of: 2),
      bytes.count <= 2 * (60 * 16_000 + 4096),
      let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16_000,
        channels: 1, interleaved: false),
      let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(bytes.count / 2)),
      let samples = buffer.int16ChannelData?[0]
    else { return nil }
    buffer.frameLength = buffer.frameCapacity
    bytes.copyBytes(to: UnsafeMutableRawBufferPointer(start: samples, count: bytes.count))
    return buffer
  }

  private func transcribe(_ buffer: AVAudioPCMBuffer, id: UUID) {
    guard let service = SFSpeechRecognizer(), service.isAvailable else { return finish("unavailable") }
    recognizer = service
    let request = SFSpeechAudioBufferRecognitionRequest()
    request.requiresOnDeviceRecognition = service.supportsOnDeviceRecognition
    request.shouldReportPartialResults = false
    request.taskHint = .dictation
    task = service.recognitionTask(with: request) { [weak self] result, error in
      DispatchQueue.main.async {
        guard let self, self.session == id else { return }
        if let result, result.isFinal {
          let text = result.bestTranscription.formattedString
            .trimmingCharacters(in: .whitespacesAndNewlines)
          self.finish(text.isEmpty ? "empty" : "ready", text: text)
        } else if error != nil {
          self.finish("unavailable")
        }
      }
    }
    request.append(buffer)
    request.endAudio()
  }

  @objc private func backgrounded() { finish("cancelled") }

  private func finish(_ status: String, text: String = "") {
    guard let invoke = pending else { return }
    session = nil
    pending = nil
    timeout?.cancel()
    timeout = nil
    navigation = nil
    NotificationCenter.default.removeObserver(self)
    if status != "ready" { task?.cancel() }
    task = nil
    recognizer = nil
    invoke.resolve(["status": status, "text": text])
  }
}
