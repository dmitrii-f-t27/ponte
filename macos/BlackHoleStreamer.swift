import AudioToolbox
import CoreAudio
import Darwin
import Foundation

/// Persistent zero-disk-IO CoreAudio HALOutput streamer into BlackHole 2ch.
/// Reads framed 48 kHz mono Float32 packets from stdin:
///   - "PCM!" + uint32_le(sampleCount) + float32[sampleCount]
///   - "CLR!" + uint32_le(0)  (flushes ring buffer immediately)
final class FloatRingBuffer {
    private var storage: [Float]
    private let capacity: Int
    private var readIdx: Int = 0
    private var writeIdx: Int = 0
    private var count: Int = 0
    private var lock = os_unfair_lock_s()

    init(capacity: Int) {
        self.capacity = max(48000, capacity)
        self.storage = [Float](repeating: 0.0, count: self.capacity)
    }

    func clear() {
        os_unfair_lock_lock(&lock)
        readIdx = 0
        writeIdx = 0
        count = 0
        os_unfair_lock_unlock(&lock)
    }

    func write(_ samples: UnsafeBufferPointer<Float>) {
        guard !samples.isEmpty else { return }
        os_unfair_lock_lock(&lock)
        for s in samples {
            if count == capacity {
                // Drop oldest sample if overfull so latency never grows unbounded
                readIdx = (readIdx + 1) % capacity
                count -= 1
            }
            storage[writeIdx] = s
            writeIdx = (writeIdx + 1) % capacity
            count += 1
        }
        os_unfair_lock_unlock(&lock)
    }

    func renderStereoInterleaved(into outPtr: UnsafeMutablePointer<Float>, frames: Int) {
        os_unfair_lock_lock(&lock)
        for i in 0..<frames {
            let sample: Float
            if count > 0 {
                sample = storage[readIdx]
                readIdx = (readIdx + 1) % capacity
                count -= 1
            } else {
                sample = 0.0
            }
            outPtr[i * 2] = sample
            outPtr[i * 2 + 1] = sample
        }
        os_unfair_lock_unlock(&lock)
    }
}

private func caDeviceName(_ id: AudioDeviceID) -> String? {
    var addr = AudioObjectPropertyAddress(
        mSelector: kAudioObjectPropertyName,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain
    )
    var cfName: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &size, &cfName) == noErr,
          let cf = cfName?.takeUnretainedValue()
    else { return nil }
    return cf as String
}

private func hasOutputChannels(_ id: AudioDeviceID) -> Bool {
    var addr = AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyStreams,
        mScope: kAudioObjectPropertyScopeOutput,
        mElement: kAudioObjectPropertyElementMain
    )
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(id, &addr, 0, nil, &size) == noErr else { return false }
    return size >= UInt32(MemoryLayout<AudioStreamID>.size)
}

private func findOutputDeviceID(matching targetName: String) -> AudioDeviceID? {
    var addr = AudioObjectPropertyAddress(
        mSelector: kAudioHardwarePropertyDevices,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain
    )
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr,
          size > 0
    else { return nil }
    let count = Int(size) / MemoryLayout<AudioDeviceID>.size
    var ids = [AudioDeviceID](repeating: 0, count: count)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr else {
        return nil
    }
    let needle = targetName.lowercased()
    for id in ids where hasOutputChannels(id) {
        if let name = caDeviceName(id), name.lowercased().contains(needle) {
            return id
        }
    }
    return nil
}

private func readExact(fd: Int32, buf: UnsafeMutableRawPointer, count: Int) -> Bool {
    var offset = 0
    while offset < count {
        let n = Darwin.read(fd, buf.advanced(by: offset), count - offset)
        if n == 0 { return false }
        if n < 0 {
            if errno == EINTR { continue }
            return false
        }
        offset += n
    }
    return true
}

private let renderCallback: AURenderCallback = { inRefCon, _, _, _, inNumberFrames, ioData in
    guard let ioData = ioData else { return noErr }
    let ring = Unmanaged<FloatRingBuffer>.fromOpaque(inRefCon).takeUnretainedValue()
    let abl = UnsafeMutableAudioBufferListPointer(ioData)
    guard let first = abl.first, let data = first.mData else { return noErr }
    let outFloats = data.assumingMemoryBound(to: Float.self)
    ring.renderStereoInterleaved(into: outFloats, frames: Int(inNumberFrames))
    return noErr
}

var targetDeviceName = "BlackHole 2ch"
let args = CommandLine.arguments
var idx = 1
while idx < args.count {
    if args[idx] == "--device", idx + 1 < args.count {
        targetDeviceName = args[idx + 1]
        idx += 2
    } else {
        idx += 1
    }
}

guard var deviceID = findOutputDeviceID(matching: targetDeviceName) else {
    fputs("BlackHoleStreamer: output device '\(targetDeviceName)' not found\n", stderr)
    exit(2)
}

var desc = AudioComponentDescription(
    componentType: kAudioUnitType_Output,
    componentSubType: kAudioUnitSubType_HALOutput,
    componentManufacturer: kAudioUnitManufacturer_Apple,
    componentFlags: 0,
    componentFlagsMask: 0
)
guard let comp = AudioComponentFindNext(nil, &desc) else {
    fputs("BlackHoleStreamer: HALOutput AudioComponent not found\n", stderr)
    exit(3)
}

var audioUnitOpt: AudioComponentInstance?
guard AudioComponentInstanceNew(comp, &audioUnitOpt) == noErr, let audioUnit = audioUnitOpt else {
    fputs("BlackHoleStreamer: AudioComponentInstanceNew failed\n", stderr)
    exit(4)
}

guard AudioUnitSetProperty(
    audioUnit,
    kAudioOutputUnitProperty_CurrentDevice,
    kAudioUnitScope_Global,
    0,
    &deviceID,
    UInt32(MemoryLayout<AudioDeviceID>.size)
) == noErr else {
    fputs("BlackHoleStreamer: failed to bind HALOutput to device \(deviceID)\n", stderr)
    exit(5)
}

var streamFmt = AudioStreamBasicDescription(
    mSampleRate: 48000.0,
    mFormatID: kAudioFormatLinearPCM,
    mFormatFlags: kAudioFormatFlagIsFloat | kAudioFormatFlagIsPacked,
    mBytesPerPacket: 8,
    mFramesPerPacket: 1,
    mBytesPerFrame: 8,
    mChannelsPerFrame: 2,
    mBitsPerChannel: 32,
    mReserved: 0
)
guard AudioUnitSetProperty(
    audioUnit,
    kAudioUnitProperty_StreamFormat,
    kAudioUnitScope_Input,
    0,
    &streamFmt,
    UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
) == noErr else {
    fputs("BlackHoleStreamer: failed to set 48kHz Float32 stereo stream format\n", stderr)
    exit(6)
}

let ring = FloatRingBuffer(capacity: 48000 * 45)
let ringRef = Unmanaged.passRetained(ring)
var cbStruct = AURenderCallbackStruct(
    inputProc: renderCallback,
    inputProcRefCon: ringRef.toOpaque()
)
guard AudioUnitSetProperty(
    audioUnit,
    kAudioUnitProperty_SetRenderCallback,
    kAudioUnitScope_Input,
    0,
    &cbStruct,
    UInt32(MemoryLayout<AURenderCallbackStruct>.size)
) == noErr else {
    fputs("BlackHoleStreamer: failed to attach render callback\n", stderr)
    exit(7)
}

guard AudioUnitInitialize(audioUnit) == noErr,
      AudioOutputUnitStart(audioUnit) == noErr
else {
    fputs("BlackHoleStreamer: failed to start AudioUnit\n", stderr)
    exit(8)
}

print("READY device=\(deviceID)")
fflush(stdout)

var header = [UInt8](repeating: 0, count: 8)
var sampleBuf = [Float](repeating: 0, count: 48000 * 10)

while true {
    let okHdr = header.withUnsafeMutableBytes { rawPtr in
        readExact(fd: STDIN_FILENO, buf: rawPtr.baseAddress!, count: 8)
    }
    if !okHdr { break }

    let magic = String(bytes: header[0..<4], encoding: .ascii) ?? ""
    let sampleCount = Int(
        UInt32(header[4])
            | (UInt32(header[5]) << 8)
            | (UInt32(header[6]) << 16)
            | (UInt32(header[7]) << 24)
    )

    if magic == "CLR!" {
        ring.clear()
        continue
    }
    if magic != "PCM!" || sampleCount < 0 || sampleCount > 48000 * 30 {
        break
    }
    if sampleCount == 0 { continue }

    if sampleBuf.count < sampleCount {
        sampleBuf = [Float](repeating: 0, count: sampleCount)
    }
    let byteCount = sampleCount * MemoryLayout<Float>.size
    let okBody = sampleBuf.withUnsafeMutableBytes { rawPtr in
        readExact(fd: STDIN_FILENO, buf: rawPtr.baseAddress!, count: byteCount)
    }
    if !okBody { break }

    sampleBuf.withUnsafeBufferPointer { ptr in
        let slice = UnsafeBufferPointer(rebasing: ptr[0..<sampleCount])
        ring.write(slice)
    }
}

AudioOutputUnitStop(audioUnit)
AudioUnitUninitialize(audioUnit)
AudioComponentInstanceDispose(audioUnit)
ringRef.release()
