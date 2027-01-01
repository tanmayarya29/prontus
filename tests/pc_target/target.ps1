# A small window for tests/real_pc.py to work in. Save writes what is in the box to the file given.
param([string]$Out)
Add-Type -AssemblyName System.Windows.Forms
$form = New-Object Windows.Forms.Form -Property @{Text = 'Prontus Test'; Width = 460; Height = 260; TopMost = $true; StartPosition = 'CenterScreen'}
$name = New-Object Windows.Forms.TextBox -Property @{Left = 120; Top = 30; Width = 260; AccessibleName = 'Name'}
$secret = New-Object Windows.Forms.TextBox -Property @{Left = 120; Top = 70; Width = 260; AccessibleName = 'Password'; UseSystemPasswordChar = $true}
$save = New-Object Windows.Forms.Button -Property @{Left = 120; Top = 120; Width = 100; Text = 'Save'}
$save.Add_Click({ [IO.File]::WriteAllText($Out, $name.Text) })
$form.Controls.AddRange(@($name, $secret, $save))
$form.Add_Shown({ $form.Activate() })
[void]$form.ShowDialog()
