param(
    [Parameter(Mandatory)] [string] $MailboxAddress,
    [Parameter(Mandatory)] [string] $OutOfScopeAppId
)

Connect-ExchangeOnline
New-Mailbox -Shared -Name "DIAL HR" -Alias hr -PrimarySmtpAddress $MailboxAddress
Test-ServicePrincipalAuthorization -Identity $OutOfScopeAppId -Resource $MailboxAddress
