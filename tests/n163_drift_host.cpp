// Plays one Namco 163 channel through the same steps as CN163::Process and CN163::EndFrame.
// Prints the sample range of the first and the last 30 seconds: "min max min max".
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "Blip_Buffer.h"
#include "Namco163Audio.h"

int main(int argc, char **argv) {
	if (argc != 3) return 2;
	const int bass = std::atoi(argv[1]), seconds = std::atoi(argv[2]);
	Blip_Buffer buffer;
	buffer.set_sample_rate(44100, 100);
	buffer.clock_rate(1789773);
	Blip_Synth<blip_good_quality> synth;
	synth.treble_eq(blip_eq_t(-24, 12000, 44100));
	buffer.bass_freq(bass);

	Namco163Audio chip;
	auto write = [&](int address, int value) {
		chip.WriteRegister(0xF800, address);
		chip.WriteRegister(0x4800, value);
	};
	const int wave[32] = {0,2,3,4,5,6,7,7,8,8,9,9,10,10,11,11,12,12,0,0,2,2,4,4,6,0,0,2,2,4,4,6};
	for (int i = 0; i < 16; ++i) write(i, wave[2 * i] | wave[2 * i + 1] << 4);
	const unsigned period = unsigned(46.25 * 32 * 983040 / 1789773.0);
	write(0x78, period & 0xFF);
	write(0x7A, period >> 8 & 0xFF);
	write(0x7C, (period >> 16 & 3) | (256 - 32));
	write(0x7E, 0);

	std::vector<blip_amplitude_t> samples(4000);
	int first[2] = {32767, -32768}, last[2] = {32767, -32768};
	for (int frame = 0; frame < seconds * 60; ++frame) {
		const int row = int(frame / 60.0 / 0.1190476) % 4;
		write(0x7F, row == 2 ? 11 : row == 3 ? 8 : 0);
		synth.volume((1.5 + chip.GetNumberOfChannels() / 1.5) * 1.1 * 0.7, 1600);
		const uint32_t length = 29780;
		for (uint32_t now = 0; now < length; ++now) {
			const uint32_t skip = std::min(chip.ClockAudioMaxSkip(), length - now);
			chip.SkipClockAudio(skip);
			now += skip;
			if (now >= length) break;
			synth.update(now, -chip.ClockAudio(), &buffer);
		}
		buffer.end_frame(length);
		const long count = buffer.read_samples(samples.data(), buffer.samples_avail());
		for (long i = 0; i < count; ++i) {
			if (frame < 1800) { first[0] = std::min<int>(first[0], samples[i]); first[1] = std::max<int>(first[1], samples[i]); }
			if (frame >= seconds * 60 - 1800) { last[0] = std::min<int>(last[0], samples[i]); last[1] = std::max<int>(last[1], samples[i]); }
		}
	}
	std::printf("%d %d %d %d\n", first[0], first[1], last[0], last[1]);
}
