param(
    [Parameter(Mandatory)] [string] $AppId,
    [Parameter(Mandatory)] [string] $ObjectId,
    [Parameter(Mandatory)] [string] $AdminUpn,
    [Parameter(Mandatory)] [string] $MailboxAddress
)

Connect-ExchangeOnline
Enable-OrganizationCustomization
New-ServicePrincipal -AppId $AppId -ObjectId $ObjectId -DisplayName "nhi-dial-inbox-agent"
New-Mailbox -Shared -Name "DIAL Quotes" -Alias quotes -PrimarySmtpAddress $MailboxAddress
Add-MailboxPermission -Identity quotes -User $AdminUpn -AccessRights FullAccess
New-ManagementScope -Name "DIAL-Quotes-Mailbox" -RecipientRestrictionFilter "PrimarySmtpAddress -eq '$MailboxAddress'"
New-ManagementRoleAssignment -App $AppId -Role "Application Mail.Read" -CustomResourceScope "DIAL-Quotes-Mailbox"
New-ManagementRoleAssignment -App $AppId -Role "Application Mail.Send" -CustomResourceScope "DIAL-Quotes-Mailbox"
Test-ServicePrincipalAuthorization -Identity $AppId -Resource $MailboxAddress
Test-ServicePrincipalAuthorization -Identity $AppId -Resource $AdminUpn
