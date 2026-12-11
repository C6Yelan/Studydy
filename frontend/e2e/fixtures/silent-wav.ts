/**
 * 產生可指定長度的靜音 WAV 音檔。
 *
 * 主要內容：提供穩定的媒體長度，用於驗證播放、播放互斥與串流音訊分段。
 * 關係：供語音對話、教材工具與 Podcast 的 mock 音訊回應使用。
 */

export function silentWav(seconds: number): Buffer {
  const sampleRate = 24_000;
  const bytesPerSample = 2;
  const headerSize = 44;
  const dataSize = Math.round(sampleRate * seconds) * bytesPerSample;
  const wav = Buffer.alloc(headerSize + dataSize);

  wav.write("RIFF", 0);
  wav.writeUInt32LE(wav.length - 8, 4);
  wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(sampleRate, 24);
  wav.writeUInt32LE(sampleRate * bytesPerSample, 28);
  wav.writeUInt16LE(bytesPerSample, 32);
  wav.writeUInt16LE(bytesPerSample * 8, 34);
  wav.write("data", 36);
  wav.writeUInt32LE(dataSize, 40);
  return wav;
}
