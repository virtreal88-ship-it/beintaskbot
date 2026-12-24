package unified

import (
    "context"
    "encoding/binary"
    "os"
    "os/exec"
    "testing"
)

func TestPCMVoiceWaveform(t *testing.T){
    pcm:=make([]byte,128)
    for i:=32;i<64;i++ {binary.LittleEndian.PutUint16(pcm[i*2:],32768)}
    waveform,err:=pcmWaveform(pcm)
    if err!=nil||len(waveform)!=64||waveform[0]!=0||waveform[63]!=100 {t.Fatalf("bad waveform %v %v",waveform,err)}
    if _,err:=pcmWaveform([]byte{1});err==nil {t.Fatal("truncated PCM accepted")}
}
func TestPTTWaveformFromOpus(t *testing.T){
    if _,err:=exec.LookPath("ffmpeg");err!=nil{t.Skip("ffmpeg unavailable")}
    data,err:=os.ReadFile("testdata/browser_voice_1200ms.ogg")
    if err!=nil{t.Fatal(err)}
    waveform,err:=pttWaveform(context.Background(),data)
    if err!=nil||len(waveform)!=64 {t.Fatalf("waveform: %v %v",waveform,err)}
    for _,v:=range waveform{if v>100{t.Fatal("out of range")}}
}
