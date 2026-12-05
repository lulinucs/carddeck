# Example local authorized script for CardDeck (config/macros.json)
$stamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$out = Join-Path $PSScriptRoot "last_macro_run.txt"
"CardDeck macro executed at $stamp on $env:COMPUTERNAME" | Out-File -FilePath $out -Encoding utf8
