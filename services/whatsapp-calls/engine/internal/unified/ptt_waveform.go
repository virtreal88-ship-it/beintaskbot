package unified

import (
    "bytes"
    "context"
    "encoding/binary"
    "os/exec"
    "time"
)

// pttWaveform derives the actual voice note waveform from the already
// validated mono Ogg Opus. Never synthesize bars or alter the media bytes.
// A bounded decoder emits at most 120 seconds of 8 kHz signed PCM.
func pttWaveform(ctx context.Context, data []byte) ([]byte,error) {
    ctx,cancel:=context.WithTimeout(ctx,5*time.Second)
    defer cancel()
    cmd:=exec.CommandContext(ctx,"ffmpeg","-nostdin","-hide_banner","-loglevel","error","-xerror",
        "-protocol_whitelist","pipe","-f","ogg","-i","pipe:0","-map","0:a:0",
        "-vn","-sn","-dn","-threads","1","-ac","1","-ar","8000","-t","120.001",
        "-f","s16le","pipe:1")
    cmd.Stdin=bytes.NewReader(data)
    pcm,err:=cmd.Output()
    if err!=nil {return nil,ErrMediaRestricted}
    return pcmWaveform(pcm)
}

func pcmWaveform(pcm []byte)([]byte,error){
    if len(pcm)<2||len(pcm)%2!=0||len(pcm)>2*8000*121{return nil,ErrMediaRestricted}
    const points=64
    peaks:=make([]int,points)
    maxPeak:=0
    samples:=len(pcm)/2
    for i:=0;i<samples;i++{
        value:=int(int16(binary.LittleEndian.Uint16(pcm[i*2:])))
        if value<0{value=-value}
        index:=i*points/samples
        if value>peaks[index]{peaks[index]=value}
        if value>maxPeak{maxPeak=value}
    }
    result:=make([]byte,points)
    if maxPeak!=0{
        for i,peak:=range peaks{result[i]=byte((peak*100+maxPeak/2)/maxPeak)}
    }
    return result,nil
}
