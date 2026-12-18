<#
.SYNOPSIS  Starts (or attaches to) a desktop app, optionally does a few UI Automation steps, and prints the controls it shows: type, name, whether enabled and on screen.
.DESCRIPTION
  For a first look at a WinUI3, Uno or WPF window (what is on the screen, what a control is called, which steps open a dialog) instead of writing a one-off script.
  Steps (-Do), in order:  invoke:Name  select:Name  toggle:Name  expand:Name  text:Name=value  wait:seconds  dump
  invoke presses a button, select picks a list item or tab, toggle ticks a check box, expand opens a combo box, text sets a text box (it commits when focus moves on).
  A name is the accessible name exactly; an element that is not found stops the run and the controls that are there are printed. The app is stopped at the end
  unless it was attached to or -Keep is given. Never SendKeys: the steps use UI Automation patterns only, so nothing is typed into another window.
.EXAMPLE
  .\uia_dump.ps1 -Exe C:\x\App.exe -Do 'invoke:Connect','wait:2'
.EXAMPLE
  .\uia_dump.ps1 -Attach MyApp -Types Button,TabItem
#>
param(
    [string]$Exe,
    [string]$Attach,
    [string[]]$Do = @(),
    [string[]]$Types = @('Button', 'Edit', 'CheckBox', 'ComboBox', 'RadioButton', 'TabItem', 'ListItem', 'MenuItem', 'Hyperlink', 'Text'),
    [int]$Wait = 5,
    [switch]$Keep,
    [switch]$All
)
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
$true_ = [System.Windows.Automation.Condition]::TrueCondition
if (-not $Exe -and -not $Attach) { throw 'Give -Exe (start an app) or -Attach (the name of a running process).' }

$started = $null
if ($Exe) { $started = Start-Process -FilePath (Resolve-Path $Exe).Path -PassThru; $processId = $started.Id }
else {
    $found = Get-Process -Name $Attach -ErrorAction Stop | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if (-not $found) { throw "No window of a process named $Attach." }
    $processId = $found.Id
}

function Get-Window {
    $A::RootElement.FindFirst('Children', (New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $processId)))
}
function All-Elements { (Get-Window).FindAll('Descendants', $true_) }
function Find-Element($name) {
    foreach ($e in All-Elements) { if ($e.Current.Name -eq $name) { return $e } }
}
function Type-Of($e) { $e.Current.ControlType.ProgrammaticName.Replace('ControlType.', '') }

function Show {
    foreach ($e in All-Elements) {
        $c = $e.Current
        if (-not $c.ControlType) { continue }
        $type = Type-Of $e
        if (-not $All -and ($Types -notcontains $type -or [string]::IsNullOrWhiteSpace($c.Name))) { continue }
        '{0,-12} {1}{2}{3}' -f $type, $c.Name, $(if (-not $c.IsEnabled) { '   [disabled]' } else { '' }), $(if ($c.IsOffscreen) { '   [off screen]' } else { '' })
    }
}

try {
    $deadline = (Get-Date).AddSeconds([Math]::Max($Wait, 1) + 60)
    while (-not (Get-Window)) { if ((Get-Date) -gt $deadline) { throw 'The app showed no window.' }; Start-Sleep -Milliseconds 500 }
    Start-Sleep -Seconds $Wait
    foreach ($step in $Do) {
        $verb, $arg = $step -split ':', 2
        if ($verb -eq 'wait') { Start-Sleep -Seconds ([int]$arg); continue }
        if ($verb -eq 'dump') { "--- $step"; Show; continue }
        $name = if ($verb -eq 'text') { ($arg -split '=', 2)[0] } else { $arg }
        $element = Find-Element $name
        if (-not $element) { "step '$step': no element named '$name'"; break }
        $P = [System.Windows.Automation.ValuePattern]::Pattern
        switch ($verb) {
            'invoke' { $element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
            'select' { $element.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() }
            'toggle' { $element.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle() }
            'expand' { $element.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand() }
            'text'   {
                # the first element of that name that takes a value (a header text block has the name too)
                $box = All-Elements | Where-Object { $_.Current.Name -eq $name -and $_.GetSupportedPatterns().Count -gt 0 -and ($_.GetSupportedPatterns() -contains $P) } | Select-Object -First 1
                if (-not $box) { "step '$step': '$name' takes no text"; break }
                $box.GetCurrentPattern($P).SetValue(($arg -split '=', 2)[1])
            }
            default { "step '$step': unknown step" }
        }
        Start-Sleep -Milliseconds 800
    }
    '--- the window now'
    Show
}
finally {
    if ($started -and -not $Keep -and -not $started.HasExited) { $started.Kill() }
}
