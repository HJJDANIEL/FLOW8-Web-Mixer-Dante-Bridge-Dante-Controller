# Windows PowerShell 5.1+ / PowerShell 7. Checks RTP, SDP and sampled levels.
# No audio recordings, changes to the firewall, or external dependencies.
[CmdletBinding()]
param(
    [ipaddress]$Sender = '192.0.2.10',
    [ipaddress]$LocalAddress,
    [ipaddress]$Group = '239.69.8.1',
    [ValidateSet(2,8)][int]$Channels = 8,
    [ValidateRange(1,3600)][int]$Seconds = 20
)
$ErrorActionPreference = 'Stop'
if (-not $LocalAddress) {
    $route = Find-NetRoute -RemoteIPAddress $Sender.IPAddressToString |
        Where-Object { $_.IPAddress } | Select-Object -First 1
    if (-not $route) { throw 'Specify -LocalAddress with your wired IPv4 address.' }
    $LocalAddress = [ipaddress]$route.IPAddress
}
function Open-Flow8Receiver([ipaddress]$Address,[int]$Port) {
    $udp = [Net.Sockets.UdpClient]::new([Net.Sockets.AddressFamily]::InterNetwork)
    try {
        $udp.ExclusiveAddressUse = $false
        $udp.Client.SetSocketOption([Net.Sockets.SocketOptionLevel]::Socket,
            [Net.Sockets.SocketOptionName]::ReuseAddress,$true)
        $udp.Client.ReceiveBufferSize = 4194304
        $udp.Client.Bind([Net.IPEndPoint]::new([ipaddress]::Any,$Port))
        $udp.JoinMulticastGroup($Address,$LocalAddress)
        $udp.Client.ReceiveTimeout = 250
        return $udp
    } catch {
        $udp.Dispose()
        throw
    }
}
$origin = [Net.IPEndPoint]::new([ipaddress]::Any,0)
$packets = $gaps = $jumps = $bad = $announces = 0
$lastSeq = $lastStamp = 0
$peaks = [int[]]::new($Channels)
$rtp = $sap = $null
try {
    Write-Output "Local $LocalAddress   Source $Sender   Group $Group   Duration $Seconds s"
    $rtp = Open-Flow8Receiver $Group 5004
    $sap = Open-Flow8Receiver '239.255.255.255' 9875
    $sw = [Diagnostics.Stopwatch]::StartNew()
    while ($sw.Elapsed.TotalSeconds -lt $Seconds) {
        if ($sap.Available -gt 0) {
            $message = $sap.Receive([ref]$origin)
            if ($origin.Address.Equals($Sender) -and $message[0] -eq 32) {
                $text = [Text.Encoding]::ASCII.GetString($message)
                if ($text.Contains("c=IN IP4 $Group/") -and $text.Contains(" L24/48000/$Channels") -and
                    $text -match '(?m)^a=ptime:1(?:\.0+)?\r?$' -and $text.Contains('m=audio 5004 RTP/AVP')) {
                    if ($announces -eq 0) {
                        Write-Output $text.Substring($text.IndexOf('v=0'))
                    }
                    $announces++
                }
            }
        }
        if (-not $rtp.Client.Poll(100000,[Net.Sockets.SelectMode]::SelectRead)) { continue }
        $packet = $rtp.Receive([ref]$origin)
        if (-not $origin.Address.Equals($Sender)) { continue }
        if ($packet.Length -ne (12 + 144*$Channels) -or $packet[0] -ne 128) { $bad++; continue }
        $seq = 256*[int]$packet[2] + $packet[3]
        $stamp = 16777216L*$packet[4] + 65536L*$packet[5] + 256L*$packet[6] + $packet[7]
        if ($packets) {
            if ($seq -ne (($lastSeq + 1) % 65536)) { $gaps++ }
            if ($stamp -ne (($lastStamp + 48) % 4294967296L)) { $jumps++ }
        }
        $lastSeq = $seq
        $lastStamp = $stamp
        # Rotate the sample position to avoid always sampling the same phase
        # of a 1 kHz line-check tone. The result is not a true peak meter.
        $pos = 12 + 3*$Channels*($packets % 48)
        for ($i=0; $i -lt $Channels; $i++) {
            $sample = 65536*[int]$packet[$pos] + 256*[int]$packet[$pos+1] + $packet[$pos+2]
            if ($sample -ge 8388608) { $sample -= 16777216 }
            $peaks[$i] = [math]::Max($peaks[$i], [math]::Abs($sample))
            $pos += 3
        }
        $packets++
    }
    $rate = [math]::Round($packets/$sw.Elapsed.TotalSeconds,2)
    Write-Output "SAP=$announces RTP=$packets packets/s=$rate seq_gaps=$gaps timestamp_jumps=$jumps wrong_size=$bad"
    if ($packets) {
        $levels = foreach ($peak in $peaks) {
            if ($peak -eq 0) { '-inf' } else { [math]::Round(20*[math]::Log10($peak/8388608),1) }
        }
        Write-Output ("Sampled dBFS by channel: " + ($levels -join '  '))
    }
    if ($announces -eq 0 -or $packets -eq 0) {
        Write-Warning 'Check the selected network card, sender mode, firewall and multicast routing.'
        exit 2
    }
    if ($gaps -or $jumps -or $bad -or $rate -lt 950) {
        Write-Warning 'Packet anomalies observed. Compare with counters on the sender.'
        exit 1
    }
    Write-Output 'Transport verified. PTP and receiver playback require separate checks.'
} finally {
    if ($rtp) { $rtp.Dispose() }
    if ($sap) { $sap.Dispose() }
}
