"""
Dummy data generator for RoadRecon Android.

Creates a fresh roadrecon.db at the given path using roadrecon's OWN schema
initialisation (roadtools.roadlib.metadef.database.init(create=True) -> the
exact same code path roadrecon gather uses), then populates it with realistic
fake Azure AD / Entra ID records so the roadrecon GUI can be explored without
running a real gather against a tenant.

The data is fabricated on-device. No Microsoft endpoints are contacted.

Tables populated (the ones the GUI's Angular frontend + Flask API actually
query):
  Users, Groups, Devices, ServicePrincipals, Applications, DirectoryRoles,
  AdministrativeUnits, TenantDetails, RoleDefinitions, RoleAssignments,
  EligibleRoleAssignments, AppRoleAssignments, OAuth2PermissionGrants,
  Policys, AuthorizationPolicys, DirectorySettings, Contacts
  + the lnk_* many-to-many link tables for memberships/ownership.
"""

import datetime
import json
import os
import uuid

try:
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy import func
    from roadtools.roadlib.metadef import database as dbmod
    from roadtools.roadlib.metadef.database import (
        User, Group, Device, ServicePrincipal, Application, DirectoryRole,
        AdministrativeUnit, TenantDetail, RoleDefinition, RoleAssignment,
        EligibleRoleAssignment, AppRoleAssignment, OAuth2PermissionGrant,
        Policy, AuthorizationPolicy, DirectorySetting, Contact,
        lnk_group_member_user, lnk_group_member_group, lnk_group_member_device,
        lnk_group_member_serviceprincipal, lnk_group_owner_user,
        lnk_device_owner, lnk_application_owner_user,
        lnk_serviceprincipal_owner_user, lnk_role_member_user,
        lnk_role_member_group, lnk_au_member_user,
        lnk_policy_user_include, lnk_policy_user_include_allusers,
    )
except ImportError as ex:  # pragma: no cover
    raise ImportError(
        "dummy_data requires roadlib/roadrecon + SQLAlchemy (bundled in the APK): %s" % ex
    )


TENANT_ID = "6f8b3c2a-1d4e-4a9f-8c7b-2e5d9a4f1c3b"
TENANT_DOMAIN = "contosohk.onmicrosoft.com"
TENANT_NAME = "Contoso HK Limited"


def _uid():
    return str(uuid.uuid4())


def _now(days_ago=0, hours_ago=0):
    return datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
        days=days_ago, hours=hours_ago)


# ---------------------------------------------------------------------------
# Users (25, HK-style)
# ---------------------------------------------------------------------------
# (displayName, givenName, surname, upnLocal, department, jobTitle, ext1)
USERS = [
    ("Chan Tai Man", "Tai Man", "Chan", "taiman.chan", "Executive", "Chief Executive Officer", "CEO"),
    ("Wong Mei Ling", "Mei Ling", "Wong", "meiling.wong", "Executive", "Chief Financial Officer", "CFO"),
    ("Cheung Ka Ho", "Ka Ho", "Cheung", "kaho.cheung", "Executive", "Chief Technology Officer", "CTO"),
    ("Lee Hiu Yan", "Hiu Yan", "Lee", "hiuyan.lee", "Executive", "Chief Operating Officer", "COO"),
    ("Lam Wai Sum", "Wai Sum", "Lam", "waisum.lam", "Executive", "General Counsel", "GC"),
    ("Ng Tsz Chun", "Tsz Chun", "Ng", "tszchun.ng", "IT", "IT Director", "ITD"),
    ("Ho Wing Yin", "Wing Yin", "Ho", "wingyin.ho", "IT", "Security Administrator", "SEC"),
    ("Lau Chi Kin", "Chi Kin", "Lau", "chikin.lau", "IT", "Cloud Administrator", "CLOUD"),
    ("Leung Man Kit", "Man Kit", "Leung", "mankit.leung", "IT", "Identity Administrator", "IAM"),
    ("Yeung Siu Fung", "Siu Fung", "Yeung", "siufung.yeung", "IT", "Helpdesk Analyst", "HD1"),
    ("Tsang Pui Kei", "Pui Kei", "Tsang", "puikei.tsang", "IT", "Helpdesk Analyst", "HD2"),
    ("Kwok Hoi Ting", "Hoi Ting", "Kwok", "hoiting.kwok", "Finance", "Senior Accountant", "ACC1"),
    ("Mak Tsz Ying", "Tsz Ying", "Mak", "tszying.mak", "Finance", "Accountant", "ACC2"),
    ("Yuen Ka Chun", "Ka Chun", "Yuen", "kachun.yuen", "Finance", "Financial Analyst", "FIN"),
    ("Chu Wing Sze", "Wing Sze", "Chu", "wingsze.chu", "HR", "HR Manager", "HRM"),
    ("Fong Hiu Tung", "Hiu Tung", "Fong", "hiutung.fong", "HR", "Recruitment Specialist", "REC"),
    ("Luk Yin Lam", "Yin Lam", "Luk", "yinlam.luk", "Sales", "Sales Manager", "SLM"),
    ("Ma Ho Yin", "Ho Yin", "Ma", "hoyin.ma", "Sales", "Account Executive", "AE1"),
    ("So Tsz Wai", "Tsz Wai", "So", "tszwai.so", "Sales", "Account Executive", "AE2"),
    ("Pang Ka Yan", "Ka Yan", "Pang", "kayan.pang", "Marketing", "Marketing Manager", "MKT"),
    ("Tam Ching Man", "Ching Man", "Tam", "chingman.tam", "Operations", "Operations Manager", "OPS"),
    ("Fung Ho Ching", "Ho Ching", "Fung", "hoching.fung", "Operations", "Logistics Coordinator", "LOG"),
    ("Choi Wing Lam", "Wing Lam", "Choi", "winglam.choi", "Engineering", "Software Engineer", "ENG"),
    ("Tsui Ka Wai", "Ka Wai", "Tsui", "kawai.tsui", "Engineering", "Software Engineer", "ENG2"),
    ("Lo Pui Shan", "Pui Shan", "Lo", "puishan.lo", "Legal", "Paralegal", "LEG"),
]

DISABLED = {"waisum.lam", "hoching.fung"}
GUESTS = {"puishan.lo"}
SYNCED = {"kaho.cheung", "wingyin.ho", "chikin.lau", "mankit.leung", "puikei.tsang",
          "hoiting.kwok", "tszying.mak", "kachun.yuen", "hoching.fung", "winglam.choi"}

MFA_PHONE_APP = [{"methodType": "PhoneAppOTP", "isDefault": True},
                 {"methodType": "PhoneAppNotification", "isDefault": False}]
MFA_PHONE = [{"methodType": "OneWaySms", "isDefault": True}]

# Users with stronger MFA posture
MFA_STRONG = {"taiman.chan", "meiling.wong", "kaho.cheung", "hiuyan.lee", "wingyin.ho",
              "chikin.lau", "mankit.leung", "wingsze.chu", "chingman.tam"}
MFA_PHONE_USERS = {"siufung.yeung", "puikei.tsang", "hoiting.kwok"}
FIDO_USERS = {"taiman.chan"}


def _build_users():
    users = []
    for display, given, surname, local, dept, title, ext in USERS:
        upn = "%s@%s" % (local, TENANT_DOMAIN)
        disabled = local in DISABLED
        guest = local in GUESTS
        synced = local in SYNCED
        if local in MFA_STRONG:
            methods = MFA_PHONE_APP
        elif local in MFA_PHONE_USERS:
            methods = MFA_PHONE
        else:
            methods = []
        mfa_detail = {
            "methods": methods,
            "requirements": [{"state": "Enabled" if methods else "Disabled",
                              "requirement": "MFA"}],
        }
        search_keys = [{"key": "dGVzdC1maWRvLWtleS1kYXRh", "usage": "FIDO"}] if local in FIDO_USERS else []
        users.append(User(
            objectType="User",
            objectId=_uid(),
            accountEnabled=not disabled,
            displayName=display,
            givenName=given,
            surname=surname,
            userPrincipalName=upn,
            mail=upn,
            mailNickname=local,
            primarySMTPAddress=upn,
            proxyAddresses=["SMTP:%s" % upn,
                            "smtp:%s@contosohk.onmicrosoft.com" % local],
            otherMails=[],
            department=dept,
            jobTitle=title,
            companyName=TENANT_NAME,
            employeeId="HK%04d" % (1000 + len(users)),
            employeeType="Contractor" if guest else "Employee",
            userType="Guest" if guest else "Member",
            city="Hong Kong",
            state="HK",
            country="Hong Kong",
            usageLocation="HK",
            postalCode="999077",
            physicalDeliveryOfficeName="HK Office 25/F",
            mobile="+852 6%07d" % (1000000 + len(users) * 137),
            telephoneNumber="+852 2%07d" % (5000000 + len(users) * 91),
            createdDateTime=_now(days_ago=1800 - len(users) * 60),
            lastPasswordChangeDateTime=_now(days_ago=90 - len(users) * 3),
            refreshTokensValidFromDateTime=_now(days_ago=90 - len(users) * 3),
            dirSyncEnabled=synced,
            lastDirSyncTime=_now(days_ago=1) if synced else None,
            onPremisesDistinguishedName=(
                "CN=%s,OU=Users,OU=HK,DC=contosohk,DC=local" % display if synced else None),
            onPremisesUserPrincipalName=("%s@contosohk.local" % local) if synced else None,
            onPremisesSecurityIdentifier=(
                "S-1-5-21-3901773245-1234567890-9876543210-%d" % (1100 + len(users))) if synced else None,
            immutableId=("k" + uuid.uuid4().hex[:24]) if synced else None,
            extensionAttribute1=ext,
            strongAuthenticationDetail=mfa_detail,
            searchableDeviceKey=search_keys,
            # Exchange recipient type: -2147483648 = no mailbox (shows in the
            # GUI MFA view, which filters out 0/7/18), 0 = user mailbox.
            cloudMSExchRecipientDisplayType=(
                -2147483648 if not (len(users) % 5 == 0) else 0),
            showInAddressList=True,
            preferredLanguage="zh-HK",
            preferredDataLocation="ASI",
        ))
    return users


# ---------------------------------------------------------------------------
# Groups (10, incl. nested)
# ---------------------------------------------------------------------------
def _build_groups():
    return [
        Group(objectId=_uid(), objectType="Group", displayName="All Employees",
              description="Every employee in the organisation", mailEnabled=False,
              securityEnabled=True, groupTypes=["DynamicMembership"],
              membershipRule='user.department -anyOf ["Executive","IT","Finance","HR","Sales","Marketing","Operations","Engineering","Legal"]',
              membershipRuleProcessingState="On", isPublic=True, visibility="Public",
              createdDateTime=_now(days_ago=1700), dirSyncEnabled=True,
              lastDirSyncTime=_now(days_ago=1)),
        Group(objectId=_uid(), objectType="Group", displayName="IT Department",
              description="Information Technology team", mailEnabled=False,
              securityEnabled=True, groupTypes=[], isPublic=True, visibility="Public",
              createdDateTime=_now(days_ago=1500)),
        Group(objectId=_uid(), objectType="Group", displayName="Finance Department",
              description="Finance and accounting", mailEnabled=False, securityEnabled=True,
              groupTypes=[], isPublic=True, visibility="Public", createdDateTime=_now(days_ago=1400)),
        Group(objectId=_uid(), objectType="Group", displayName="HR Department",
              description="Human resources", mailEnabled=False, securityEnabled=True,
              groupTypes=[], isPublic=False, visibility="Private", createdDateTime=_now(days_ago=1300)),
        Group(objectId=_uid(), objectType="Group", displayName="Sales Department",
              description="Sales and business development", mailEnabled=False,
              securityEnabled=True, groupTypes=[], isPublic=True, visibility="Public",
              createdDateTime=_now(days_ago=1200)),
        Group(objectId=_uid(), objectType="Group", displayName="Executive Leadership",
              description="C-suite and directors - role assignable",
              mailEnabled=False, securityEnabled=True, groupTypes=[], isPublic=False,
              visibility="Private", isAssignableToRole=True, createdDateTime=_now(days_ago=1600)),
        Group(objectId=_uid(), objectType="Group", displayName="Global Admins",
              description="Break-glass global administrator accounts",
              mailEnabled=False, securityEnabled=True, groupTypes=[], isPublic=False,
              visibility="Private", isAssignableToRole=True, createdDateTime=_now(days_ago=900)),
        Group(objectId=_uid(), objectType="Group", displayName="Windows 11 Devices",
              description="All Windows 11 endpoints", mailEnabled=False, securityEnabled=True,
              groupTypes=["DynamicMembership"],
              membershipRule='device.deviceOSType -eq "Windows" and device.deviceOSVersion -startsWith "10.0.226"',
              membershipRuleProcessingState="On", isPublic=True, visibility="Public",
              createdDateTime=_now(days_ago=800)),
        Group(objectId=_uid(), objectType="Group", displayName="M365 E5 License Group",
              description="Users licensed with Microsoft 365 E5", mailEnabled=True,
              securityEnabled=True, groupTypes=["Unified"], mailNickname="m365e5",
              primarySMTPAddress="m365e5@contosohk.onmicrosoft.com",
              proxyAddresses=["SMTP:m365e5@contosohk.onmicrosoft.com"],
              visibility="Private", isPublic=False, createdDateTime=_now(days_ago=700)),
        Group(objectId=_uid(), objectType="Group", displayName="External Contractors",
              description="Vendors and external partners", mailEnabled=False, securityEnabled=True,
              groupTypes=[], isPublic=False, visibility="Private", createdDateTime=_now(days_ago=600)),
    ]


# ---------------------------------------------------------------------------
# Devices (8, Windows 11)
# ---------------------------------------------------------------------------
def _build_devices():
    specs = [
        # (name, manufacturer, model, trustType, compliant, managed, days, osver)
        ("DESKTOP-HKIT01", "Dell Inc.", "Latitude 7440", "Hybrid Azure AD joined", True, True, 500, "10.0.22631.3880"),
        ("DESKTOP-HKIT02", "Dell Inc.", "Latitude 7440", "Hybrid Azure AD joined", True, True, 490, "10.0.22631.3880"),
        ("DESKTOP-HKFIN01", "HP Inc.", "EliteBook 840 G10", "Hybrid Azure AD joined", True, True, 460, "10.0.22631.3737"),
        ("DESKTOP-HKSAL01", "Lenovo", "ThinkPad X1 Carbon", "Hybrid Azure AD joined", True, True, 430, "10.0.22631.3737"),
        ("DESKTOP-HKMKT01", "Lenovo", "ThinkPad T14s", "Hybrid Azure AD joined", False, True, 400, "10.0.22621.3007"),
        ("LAPTOP-CEO01", "Microsoft", "Surface Laptop 5", "Azure AD joined", True, True, 380, "10.0.22631.3880"),
        ("PHONE-HKIT01", "Apple", "iPhone 15 Pro", "Azure AD registered", True, False, 350, "17.5.1"),
        ("PHONE-HKSAL01", "Samsung", "Galaxy S24", "Azure AD registered", True, False, 320, "14.0"),
    ]
    devices = []
    for name, mfr, model, trust, compliant, managed, days, osver in specs:
        hybrid = trust == "Hybrid Azure AD joined"
        devices.append(Device(
            objectType="Device",
            objectId=_uid(),
            accountEnabled=True,
            displayName=name,
            deviceId=_uid(),
            deviceManufacturer=mfr,
            deviceModel=model,
            deviceOSType="Windows" if osver.startswith("10.0") else ("iOS" if "iPhone" in name else "Android"),
            deviceOSVersion=osver,
            deviceTrustType=trust,
            isCompliant=compliant,
            isManaged=managed,
            isRooted=False,
            dirSyncEnabled=hybrid,
            lastDirSyncTime=_now(days_ago=1) if hybrid else None,
            approximateLastLogonTimestamp=_now(days_ago=2),
            deviceOwnership="Company" if trust != "Azure AD registered" else "Personal",
            enrollmentType="MDM" if managed else None,
            deviceCategory="Corporate",
            hostnames=[name.lower() + ".contosohk.local"] if hybrid else [],
            onPremisesSecurityIdentifier=(
                "S-1-5-21-3901773245-1234567890-9876543210-%d" % (3000 + len(devices))) if hybrid else None,
            alternativeSecurityIds=[],
            keyCredentials=[],
        ))
    return devices


# ---------------------------------------------------------------------------
# Directory roles (6)
# ---------------------------------------------------------------------------
def _build_roles():
    specs = [
        ("Global Administrator", "Can manage access in all administrative features in Azure AD.", "62e90394-69f5-4237-9190-012217145e10", 1),
        ("User Administrator", "Can manage all aspects of users and groups.", "fe930be7-5e62-47db-91af-98c3a49a38b1", 2),
        ("Application Administrator", "Can create and manage all aspects of app registrations and enterprise apps.", "9b895d92-2cd3-44c7-9d02-6ab9d49b34f4", 3),
        ("Security Administrator", "Can manage security-related features in Microsoft 365.", "194ae4cb-b126-40b2-bd5b-6091b380977d", 4),
        ("Helpdesk Administrator", "Can reset passwords for non-administrators and helpdesk users.", "729827e3-9c14-49f7-bb1b-9608f156bbb8", 5),
        ("Exchange Administrator", "Can manage Microsoft 365 Exchange products.", "29232cdf-9323-42fd-ade2-1d097af2e4de", 6),
    ]
    return [DirectoryRole(objectType="DirectoryRole", objectId=_uid(),
                          displayName=dn, description=desc, isSystem=True,
                          roleDisabled=False, roleTemplateId=tid,
                          cloudSecurityIdentifier="S-1-5-21-3901773245-1234567890-9876543210-5%d" % i)
            for i, (dn, desc, tid, _) in enumerate(specs)]


# ---------------------------------------------------------------------------
# Service principals (10) + applications (10)
# ---------------------------------------------------------------------------
def _build_sps_and_apps():
    sps = [
        # (displayName, appId, firstParty, spType, appRoles)
        ("Microsoft Graph", "00000003-0000-0000-c000-000000000000", True, "Application", []),
        ("Office 365 Exchange Online", "00000002-0000-0ff1-ce00-000000000000", True, "Application", []),
        ("Microsoft Teams", "1fec8e78-bce4-4aaf-ab1b-5451cc387264", True, "Application", []),
        ("SharePoint Online", "00000003-0000-0ff1-ce00-000000000000", True, "Application", []),
        ("Azure DevOps", "499b84ac-1321-427f-aa17-267ca6975798", True, "Application", []),
        ("HR Portal", _uid(), False, "Application",
         [{"id": "9f1b2c3d-4e5f-6a7b-8c9d-0e1f2a3b4c5d", "value": "HRAdmin",
           "displayName": "HR Administrator", "description": "Manage employee records",
           "isEnabled": True, "origin": "Application"},
          {"id": "1a2b3c4d-5e6f-7a8b-9c0d-1e2f3a4b5c6d", "value": "HRReader",
           "displayName": "HR Reader", "description": "Read employee records",
           "isEnabled": True, "origin": "Application"}]),
        ("CRM System", _uid(), False, "Application", []),
        ("VPN Gateway", _uid(), False, "Application", []),
        ("SIEM Connector", _uid(), False, "Application", []),
        ("GitHub Enterprise", _uid(), False, "Application", []),
    ]
    sp_objs, app_objs = [], []
    for i, (dn, appid, firstparty, stype, approles) in enumerate(sps):
        oid = _uid()
        sp_objs.append(ServicePrincipal(
            objectType="ServicePrincipal", objectId=oid, accountEnabled=True,
            displayName=dn, appDisplayName=dn, appId=appid,
            appOwnerTenantId=TENANT_ID, servicePrincipalType=stype,
            microsoftFirstParty=firstparty, appRoleAssignmentRequired=False,
            publisherName="Microsoft" if firstparty else "Contoso HK Ltd.",
            servicePrincipalNames=(
                ["https://%s/" % dn.lower().replace(" ", "")] if firstparty
                else ["api://%s" % appid, "%s" % dn]),
            replyUrls=["https://localhost"] if not firstparty else [],
            appRoles=approles, oauth2Permissions=[], keyCredentials=[], passwordCredentials=[],
            tags=["WindowsAzureActiveDirectoryIntegratedApp"] if not firstparty else [],
            informationalUrls={"termsOfService": None, "support": None,
                               "privacy": None, "marketing": None},
        ))
        app_objs.append(Application(
            objectType="Application", objectId=_uid(), displayName=dn, appId=appid,
            availableToOtherTenants=False, publicClient=False, publisherDomain=TENANT_DOMAIN,
            identifierUris=["api://%s" % appid], replyUrls=["https://localhost"],
            appRoles=approles, oauth2Permissions=[],
            keyCredentials=[], passwordCredentials=[],
        ))
    return sp_objs, app_objs


# ---------------------------------------------------------------------------
# Administrative units, tenant, Azure role defs, policies, misc
# ---------------------------------------------------------------------------
def _compress_cidrs(cidrs):
    """Compress a comma-separated CIDR list the same way Azure AD named
    locations store it (raw deflate, base64) - roadrecon's
    parse_compressed_cidr() decompresses with wbits=-MAX_WBITS."""
    import base64
    import zlib
    co = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    data = co.compress(cidrs.encode("utf-8")) + co.flush()
    return base64.b64encode(data).decode("ascii")


def _build_misc():
    aus = [
        AdministrativeUnit(objectType="AdministrativeUnit", objectId=_uid(),
                           displayName="Hong Kong Office", description="Users in the HK office",
                           membershipType="Assigned", visibility="Public"),
        AdministrativeUnit(objectType="AdministrativeUnit", objectId=_uid(),
                           displayName="Singapore Office", description="Users in the SG office",
                           membershipType="Assigned", visibility="Public"),
        AdministrativeUnit(objectType="AdministrativeUnit", objectId=_uid(),
                           displayName="IT Operations", description="IT operational accounts",
                           membershipType="Assigned", visibility="Public"),
    ]
    tenant = TenantDetail(
        objectType="TenantDetail", objectId=TENANT_ID, displayName=TENANT_NAME,
        tenantType="AAD", country="HK", countryLetterCode="HK", city="Hong Kong",
        state="", street="1 Harbour Road", postalCode="999077",
        telephoneNumber="+852 2500 1234", preferredLanguage="en",
        dirSyncEnabled=True, companyLastDirSyncTime=_now(days_ago=1),
        createdDateTime=_now(days_ago=2000),
        verifiedDomains=[{"name": TENANT_DOMAIN, "isDefault": True, "isInitial": True,
                          "capabilities": "Email, OfficeCommunicationsOnline"}],
        assignedPlans=[{"capabilityStatus": "Enabled", "service": "exchange",
                        "servicePlanId": _uid()}],
        provisionedPlans=[{"capabilityStatus": "Enabled", "service": "exchange",
                           "servicePlanId": _uid()}],
        technicalNotificationMails=["admin@contosohk.onmicrosoft.com"],
        marketingNotificationEmails=[], securityComplianceNotificationMails=[],
        securityComplianceNotificationPhones=[], companyTags=[],
        privacyProfile={"contactEmail": "dpo@contosohk.com",
                        "statementUrl": "https://contosohk.com/privacy"},
        selfServePasswordResetPolicy={"enabled": True,
                                      "resetEmailAddress": "helpdesk@contosohk.com"},
    )
    # Azure AD (PIM) role definitions + assignments
    role_def = RoleDefinition(
        objectType="RoleDefinition", objectId=_uid(),
        displayName="Custom Role - HR Admins",
        description="Manage HR Portal application (custom role)",
        isBuiltIn=False, isEnabled=True, templateId=_uid(),
        resourceScopes=["/"], version="1",
        rolePermissions=[{"allowedResourceActions": ["microsoft.directory/applications/standard/read"],
                          "condition": None}],
    )
    role_assignment = RoleAssignment(id=_uid(), principalId=None,
                                     resourceScopes=["/"], roleDefinitionId=role_def.objectId)
    eligible_assignment = EligibleRoleAssignment(id=_uid(), principalId=None,
                                                 resourceScopes=["/"],
                                                 roleDefinitionId=role_def.objectId)
    # CA policies (policyType 18 = conditional access; 6 = named location)
    mfa_policy = Policy(
        objectType="Policy", objectId=_uid(), displayName="Require MFA for Admins",
        policyType=18, tenantDefaultPolicy=0, policyIdentifier=_uid(),
        policyDetail=[json.dumps({
            "Version": 1, "State": "Enabled",
            "Conditions": {
                "Applications": {"Include": [{"All": ["All"]}]},
                "Users": {"Include": [{"GroupId": ["exec-leadership"]}]},
            },
            "GrantControls": {"Operator": "OR", "BuiltInControls": ["Mfa"]},
        })],
    )
    block_legacy = Policy(
        objectType="Policy", objectId=_uid(), displayName="Block Legacy Authentication",
        policyType=18, tenantDefaultPolicy=0, policyIdentifier=_uid(),
        policyDetail=[json.dumps({
            "Version": 1, "State": "Enabled",
            "Conditions": {
                "Applications": {"Include": [{"All": ["All"]}]},
                "Users": {"Include": [{"All": ["All"]}]},
                "ClientAppTypes": ["exchangeActiveSync", "otherClients"],
            },
            "GrantControls": {"Operator": "OR", "BuiltInControls": ["Block"]},
        })],
    )
    hk_location = Policy(
        objectType="Policy", objectId=_uid(), displayName="Hong Kong Office IPs",
        policyType=6, tenantDefaultPolicy=0, policyIdentifier=_uid(),
        policyDetail=[json.dumps({
            "ApplyToUnknownCountry": False,
            "Categories": ["trusted"],
            "CountryIsoCodes": ["HK"],
            "CompressedCidrIpRanges": _compress_cidrs("192.168.1.0/24,10.10.0.0/16,203.0.113.0/24"),
        })],
    )
    authz = AuthorizationPolicy(
        id=_uid(), displayName="Authorization Policy", description="Default authorization policy",
        allowInvitesFrom="everyone", allowedToUseSSPR=True,
        allowedToSignUpEmailBasedSubscriptions=False,
        allowEmailVerifiedUsersToJoinOrganization=False,
        blockMsolPowerShell=True, guestUserRoleId=_uid(),
        defaultUserRolePermissions={"allowedToCreateApps": False,
                                    "allowedToCreateSecurityGroups": True,
                                    "allowedToReadOtherUsers": True},
        permissionGrantPolicyIdsAssignedToDefaultUserRole=[],
    )
    setting = DirectorySetting(
        id=_uid(), displayName="Password Rule Settings",
        templateId="5cf42378-d67d-4f36-ba46-4d8d8f4e8f6e",
        values=[{"name": "MinLength", "value": "12"}],
    )
    contacts = [
        Contact(objectType="Contact", objectId=_uid(), displayName="Alex Johnson",
                givenName="Alex", surname="Johnson", mail="alex.johnson@partnercontoso.com",
                mailNickname="alexj", companyName="Partner Contoso Ltd.",
                department="Procurement", jobTitle="Vendor Manager",
                dirSyncEnabled=True, lastDirSyncTime=_now(days_ago=1),
                proxyAddresses=["SMTP:alex.johnson@partnercontoso.com"]),
        Contact(objectType="Contact", objectId=_uid(), displayName="Sam Lee",
                givenName="Sam", surname="Lee", mail="sam.lee@outsourceasia.com",
                mailNickname="samlee", companyName="Outsource Asia",
                department="Development", jobTitle="Team Lead",
                dirSyncEnabled=True, lastDirSyncTime=_now(days_ago=1),
                proxyAddresses=["SMTP:sam.lee@outsourceasia.com"]),
    ]
    return aus, tenant, role_def, role_assignment, eligible_assignment, \
        mfa_policy, block_legacy, hk_location, authz, setting, contacts


# ---------------------------------------------------------------------------
# Link tables + OAuth grants + app role assignments
# ---------------------------------------------------------------------------
def _insert_links(engine, users, groups, devices, sps, roles, aus, contacts,
                  role_def, role_assignment, eligible_assignment, sp_by_appid):
    user_by_local = {u.userPrincipalName.split("@")[0]: u for u in users}
    group_by_name = {g.displayName: g for g in groups}

    # helper: user objectId from local part
    user_oids = {name: u.objectId for name, u in user_by_local.items()}

    links = {
        lnk_group_member_user: [],
        lnk_group_member_group: [],
        lnk_group_member_device: [],
        lnk_group_member_serviceprincipal: [],
        lnk_group_owner_user: [],
        lnk_device_owner: [],
        lnk_application_owner_user: [],
        lnk_serviceprincipal_owner_user: [],
        lnk_role_member_user: [],
        lnk_role_member_group: [],
        lnk_au_member_user: [],
        lnk_policy_user_include: [],
        lnk_policy_user_include_allusers: [],
    }

    def add(table, **kw):
        links[table].append(kw)

    # --- group memberships (users) ---
    all_emp = {"taiman.chan", "meiling.wong", "kaho.cheung", "hiuyan.lee", "tszchun.ng",
               "wingyin.ho", "chikin.lau", "mankit.leung", "siufung.yeung", "puikei.tsang",
               "hoiting.kwok", "tszying.mak", "kachun.yuen", "wingsze.chu", "hiutung.fong",
               "yinlam.luk", "hoyin.ma", "tszwai.so", "kayan.pang", "chingman.tam",
               "winglam.choi", "kawai.tsui"}
    for local in all_emp:
        add(lnk_group_member_user, Group=group_by_name["All Employees"].objectId,
            User=user_oids[local])
    it_members = ["tszchun.ng", "wingyin.ho", "chikin.lau", "mankit.leung",
                  "siufung.yeung", "puikei.tsang"]
    for local in it_members:
        add(lnk_group_member_user, Group=group_by_name["IT Department"].objectId,
            User=user_oids[local])
    for local in ["hoiting.kwok", "tszying.mak", "kachun.yuen"]:
        add(lnk_group_member_user, Group=group_by_name["Finance Department"].objectId,
            User=user_oids[local])
    for local in ["wingsze.chu", "hiutung.fong"]:
        add(lnk_group_member_user, Group=group_by_name["HR Department"].objectId,
            User=user_oids[local])
    for local in ["yinlam.luk", "hoyin.ma", "tszwai.so", "kayan.pang"]:
        add(lnk_group_member_user, Group=group_by_name["Sales Department"].objectId,
            User=user_oids[local])
    for local in ["taiman.chan", "meiling.wong", "kaho.cheung", "hiuyan.lee", "waisum.lam"]:
        add(lnk_group_member_user, Group=group_by_name["Executive Leadership"].objectId,
            User=user_oids[local])
    for local in ["taiman.chan", "wingyin.ho", "chikin.lau"]:
        add(lnk_group_member_user, Group=group_by_name["Global Admins"].objectId,
            User=user_oids[local])
    for local in ["taiman.chan", "meiling.wong", "kaho.cheung", "tszchun.ng",
                  "wingyin.ho", "wingsze.chu", "chingman.tam"]:
        add(lnk_group_member_user, Group=group_by_name["M365 E5 License Group"].objectId,
            User=user_oids[local])
    for local in ["puishan.lo"]:
        add(lnk_group_member_user, Group=group_by_name["External Contractors"].objectId,
            User=user_oids[local])

    # --- nested groups ---
    nested = [("IT Department", "All Employees"), ("Finance Department", "All Employees"),
              ("HR Department", "All Employees"), ("Sales Department", "All Employees"),
              ("Executive Leadership", "All Employees"),
              ("Global Admins", "Executive Leadership")]
    for child, parent in nested:
        add(lnk_group_member_group, Group=group_by_name[parent].objectId,
            childGroup=group_by_name[child].objectId)

    # --- group owners ---
    owners = [("IT Department", "tszchun.ng"), ("Finance Department", "meiling.wong"),
              ("HR Department", "wingsze.chu"), ("Sales Department", "yinlam.luk"),
              ("Executive Leadership", "taiman.chan"), ("M365 E5 License Group", "kaho.cheung")]
    for grp, owner in owners:
        add(lnk_group_owner_user, Group=group_by_name[grp].objectId,
            User=user_oids[owner])

    # --- devices: owners + Windows 11 group ---
    dev_owners = [("DESKTOP-HKIT01", "chikin.lau"), ("DESKTOP-HKIT02", "mankit.leung"),
                  ("DESKTOP-HKFIN01", "hoiting.kwok"), ("DESKTOP-HKSAL01", "yinlam.luk"),
                  ("DESKTOP-HKMKT01", "kayan.pang"), ("LAPTOP-CEO01", "taiman.chan"),
                  ("PHONE-HKIT01", "wingyin.ho"), ("PHONE-HKSAL01", "hoyin.ma")]
    for dev_name, owner_local in dev_owners:
        dev = next(d for d in devices if d.displayName == dev_name)
        add(lnk_device_owner, Device=dev.objectId, User=user_oids[owner_local])
    for dev in devices:
        if dev.deviceOSType == "Windows":
            add(lnk_group_member_device, Group=group_by_name["Windows 11 Devices"].objectId,
                Device=dev.objectId)

    # --- service principals: owners + group membership ---
    sp_owners = [("HR Portal", "wingsze.chu"), ("CRM System", "yinlam.luk"),
                 ("VPN Gateway", "chikin.lau"), ("SIEM Connector", "wingyin.ho"),
                 ("GitHub Enterprise", "kaho.cheung"), ("Azure DevOps", "tszchun.ng")]
    for sp_name, owner_local in sp_owners:
        sp = next(s for s in sps if s.displayName == sp_name)
        add(lnk_serviceprincipal_owner_user, ServicePrincipal=sp.objectId,
            User=user_oids[owner_local])
    for sp in sps:
        if sp.displayName in ("HR Portal", "CRM System", "VPN Gateway", "SIEM Connector",
                              "GitHub Enterprise"):
            add(lnk_group_member_serviceprincipal,
                Group=group_by_name["External Contractors"].objectId,
                ServicePrincipal=sp.objectId)

    # --- applications owners ---
    app_owners = [("HR Portal", "wingsze.chu"), ("CRM System", "yinlam.luk"),
                  ("VPN Gateway", "chikin.lau"), ("SIEM Connector", "wingyin.ho"),
                  ("GitHub Enterprise", "kaho.cheung")]
    for app_name, owner_local in app_owners:
        app = next(a for a in _app_cache if a.displayName == app_name)
        add(lnk_application_owner_user, Application=app.objectId,
            User=user_oids[owner_local])

    # --- directory role members ---
    role_members = {
        "Global Administrator": ["taiman.chan", "wingyin.ho"],
        "User Administrator": ["mankit.leung", "wingsze.chu"],
        "Application Administrator": ["chikin.lau"],
        "Security Administrator": ["wingyin.ho"],
        "Helpdesk Administrator": ["siufung.yeung", "puikei.tsang"],
        "Exchange Administrator": ["hoiting.kwok"],
    }
    for role_name, locals_ in role_members.items():
        role = next(r for r in roles if r.displayName == role_name)
        for local in locals_:
            add(lnk_role_member_user, DirectoryRole=role.objectId, User=user_oids[local])
    # Global Admins group is also a member of the Global Administrator role
    add(lnk_role_member_group,
        DirectoryRole=next(r for r in roles if r.displayName == "Global Administrator").objectId,
        Group=group_by_name["Global Admins"].objectId)

    # --- administrative units ---
    au_members = {
        "Hong Kong Office": ["taiman.chan", "meiling.wong", "kaho.cheung", "hiuyan.lee",
                             "tszchun.ng", "wingyin.ho", "chikin.lau", "wingsze.chu",
                             "yinlam.luk", "kayan.pang", "chingman.tam"],
        "Singapore Office": ["hoyin.ma", "tszwai.so", "winglam.choi"],
        "IT Operations": ["chikin.lau", "mankit.leung", "siufung.yeung", "puikei.tsang"],
    }
    for au_name, locals_ in au_members.items():
        au = next(a for a in aus if a.displayName == au_name)
        for local in locals_:
            add(lnk_au_member_user, AdministrativeUnit=au.objectId, User=user_oids[local])

    # --- policy user includes (CA policies apply to admins / all) ---
    admin_locals = ["taiman.chan", "meiling.wong", "kaho.cheung", "hiuyan.lee",
                    "tszchun.ng", "wingyin.ho", "chikin.lau", "mankit.leung"]
    mfa_policy_oid = _mfa_policy_oid
    for local in admin_locals:
        add(lnk_policy_user_include, Policy=mfa_policy_oid, User=user_oids[local])
    # "Block Legacy Auth" applies to all users -> allusers link
    add(lnk_policy_user_include_allusers, Policy=_block_legacy_oid)

    # --- Azure role assignments (principalId filled after users exist) ---
    role_assignment.principalId = user_oids["wingsze.chu"]
    eligible_assignment.principalId = group_by_name["Executive Leadership"].objectId

    # --- OAuth2 permission grants (client SP -> Microsoft Graph) ---
    graph_sp = sp_by_appid["00000003-0000-0000-c000-000000000000"]
    hr_sp = next(s for s in sps if s.displayName == "HR Portal")
    grants = []
    for i, (client, principal, scope) in enumerate([
        (hr_sp, "wingsze.chu", "User.Read.All Mail.Read"),
        (hr_sp, None, "User.Read.All"),
        (next(s for s in sps if s.displayName == "CRM System"), "yinlam.luk", "User.Read"),
        (next(s for s in sps if s.displayName == "SIEM Connector"), None, "Directory.Read.All"),
    ]):
        grants.append(OAuth2PermissionGrant(
            objectId=_uid(), clientId=client.objectId,
            consentType="Principal" if principal else "AllPrincipals",
            principalId=user_oids[principal] if principal else None,
            resourceId=graph_sp.objectId, scope=scope,
            startTime=_now(days_ago=300), expiryTime=_now(days_ago=-90),  # expires in 90 days
        ))

    # --- app role assignments (HR Portal roles) ---
    hr_roles = next(s for s in sps if s.displayName == "HR Portal").appRoles
    approles = [
        AppRoleAssignment(objectType="AppRoleAssignment", objectId=_uid(),
                          creationTimestamp=_now(days_ago=100),
                          id="00000000-0000-0000-0000-000000000000",
                          principalDisplayName="Chu Wing Sze",
                          principalId=user_oids["wingsze.chu"], principalType="User",
                          resourceDisplayName="HR Portal", resourceId=hr_sp.objectId),
        AppRoleAssignment(objectType="AppRoleAssignment", objectId=_uid(),
                          creationTimestamp=_now(days_ago=80),
                          id=hr_roles[0]["id"],
                          principalDisplayName="Fong Hiu Tung",
                          principalId=user_oids["hiutung.fong"], principalType="User",
                          resourceDisplayName="HR Portal", resourceId=hr_sp.objectId),
        AppRoleAssignment(objectType="AppRoleAssignment", objectId=_uid(),
                          creationTimestamp=_now(days_ago=60),
                          id=hr_roles[1]["id"],
                          principalDisplayName="IT Department",
                          principalId=group_by_name["IT Department"].objectId,
                          principalType="Group",
                          resourceDisplayName="HR Portal", resourceId=hr_sp.objectId),
    ]
    return links, grants, approles


# The two policy objectIds are stashed here by generate_dummy_db before
# _insert_links runs (avoids passing many args around).
_mfa_policy_oid = None
_block_legacy_oid = None
_app_cache = []


def generate_dummy_db(db_path):
    """Create a fresh roadrecon.db at db_path populated with dummy data.

    Uses roadrecon's own schema creation (roadlib database.init(create=True)),
    inserts records via the SQLAlchemy ORM, and returns a summary string.
    """
    global _mfa_policy_oid, _block_legacy_oid, _app_cache
    d = os.path.dirname(os.path.abspath(db_path))
    if d and not os.path.isdir(d):
        os.makedirs(d)

    dburl = "sqlite:///" + db_path
    engine = dbmod.init(True, dburl)  # drop_all + create_all -> exact roadrecon schema

    Session = sessionmaker(bind=engine)
    session = Session()

    users = _build_users()
    groups = _build_groups()
    devices = _build_devices()
    roles = _build_roles()
    sps, apps = _build_sps_and_apps()
    aus, tenant, role_def, role_assignment, eligible_assignment, \
        mfa_policy, block_legacy, hk_location, authz, setting, contacts = _build_misc()
    _mfa_policy_oid = mfa_policy.objectId
    _block_legacy_oid = block_legacy.objectId
    _app_cache = apps

    session.add_all(users + groups + devices + roles + sps + apps + aus)
    session.add_all([tenant, role_def, role_assignment, eligible_assignment,
                     mfa_policy, block_legacy, hk_location, authz, setting])
    session.add_all(contacts)
    session.commit()

    sp_by_appid = {sp.appId: sp for sp in sps}
    links, grants, approles = _insert_links(
        engine, users, groups, devices, sps, roles, aus, contacts,
        role_def, role_assignment, eligible_assignment, sp_by_appid)
    session.add_all(grants + approles)
    session.commit()

    with engine.begin() as conn:
        for table, rows in links.items():
            if rows:
                conn.execute(table.insert(), rows)

    # ---- summary ----
    counts = {
        "Users": session.query(func.count(User.objectId)).scalar(),
        "Groups": session.query(func.count(Group.objectId)).scalar(),
        "Devices": session.query(func.count(Device.objectId)).scalar(),
        "DirectoryRoles": session.query(func.count(DirectoryRole.objectId)).scalar(),
        "ServicePrincipals": session.query(func.count(ServicePrincipal.objectId)).scalar(),
        "Applications": session.query(func.count(Application.objectId)).scalar(),
        "AdministrativeUnits": session.query(func.count(AdministrativeUnit.objectId)).scalar(),
        "Contacts": session.query(func.count(Contact.objectId)).scalar(),
        "RoleDefinitions": session.query(func.count(RoleDefinition.objectId)).scalar(),
        "RoleAssignments": session.query(func.count(RoleAssignment.id)).scalar(),
        "EligibleRoleAssignments": session.query(func.count(EligibleRoleAssignment.id)).scalar(),
        "AppRoleAssignments": session.query(func.count(AppRoleAssignment.objectId)).scalar(),
        "OAuth2PermissionGrants": session.query(func.count(OAuth2PermissionGrant.objectId)).scalar(),
        "Policys": session.query(func.count(Policy.objectId)).scalar(),
        "TenantDetails": session.query(func.count(TenantDetail.objectId)).scalar(),
        "AuthorizationPolicys": session.query(func.count(AuthorizationPolicy.id)).scalar(),
        "DirectorySettings": session.query(func.count(DirectorySetting.id)).scalar(),
    }
    from sqlalchemy import select
    link_counts = {}
    with engine.connect() as conn:
        for table in links:
            if links[table]:
                link_counts[table.name] = conn.execute(
                    select(func.count()).select_from(table)).scalar()

    session.close()
    engine.dispose()

    lines = ["Dummy Azure AD tenant generated: %s" % TENANT_NAME,
             "  Tenant ID: %s" % TENANT_ID]
    for name, c in counts.items():
        lines.append("  %-26s %d" % (name, c))
    for name, c in sorted(link_counts.items()):
        lines.append("  %-26s %d" % (name, c))
    return "\n".join(lines)
