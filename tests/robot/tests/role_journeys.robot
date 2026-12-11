*** Settings ***
Resource    ../resources/Common.resource
Library    ../resources/RoleAccounts.py
Suite Setup    Open Instructor Portal
Suite Teardown    Close Spaceport Browser
Test Tags    journey
Test Teardown    Run Keyword If Test Failed    Capture Debug Artifact    ${TEST NAME}

*** Test Cases ***
Instructor Can Open Course Creation Form
    [Tags]    instructor
    Go To    ${BASE_URL}/courses
    Page Header Should Be    Courses
    Click When Ready    button:text-is("Add a Course")
    Page Should Contain Text    Add a Course
    Page Should Contain Text    I understand the difference between a course and a class.

Instructor Can Edit Course And Open Class Scheduling Form
    [Tags]    instructor
    Go To    ${BASE_URL}/courses/${ROLE_COURSE_ID}
    Page Header Should Be    Robot UI Journey Course
    Click When Ready    button:text-is("Edit Course")
    Page Should Contain Text    Edit Course
    Go To    ${BASE_URL}/courses/${ROLE_COURSE_ID}
    Click When Ready    button:text-is("Add a Class")
    Page Should Contain Text    Add a Class
    Page Should Contain Text    Time and Date

Instructor Can Review And Edit Class Attendance
    [Tags]    instructor
    Go To    ${BASE_URL}/classes/${ROLE_SESSION_ID}
    Page Header Should Be    Class Details
    Page Should Contain Text    Student Emails
    Page Should Contain Text    Mark Attendance
    Click When Ready    button:text-is("Edit Class")
    Page Should Contain Text    Edit Class

Instructor Cannot Open Director Administration
    [Tags]    instructor
    Go To    ${BASE_URL}/admin
    Page Should Contain Text    The page you requested can't be found!

Member Pays For Consumables With Protocoin
    [Tags]    member    payment
    Switch To Payment Member
    Go To    ${BASE_URL}/paymaster
    Page Header Should Be    Paymaster
    Fill Text Safely    input[aria-label="Consumables amount"]    1.00
    Fill Text Safely    input[aria-label="Consumables memo"]    Robot UI payment test
    Click When Ready    form[data-testid="pay-consumables-form"] button:text-is("Pay with Protocoin")
    Page Should Contain Text    Success!
    Go To    ${BASE_URL}/transactions
    Page Should Contain Text    Consumables
    Page Should Contain Text    Robot UI payment test

Director Can Open Portal Administration
    [Tags]    director
    Ensure Director Session
    Go To    ${BASE_URL}/admin
    Page Header Should Be    Portal Admin
    Page Should Contain Text    Ready to Vet
    Page Should Contain Text    Member Data Backup
    Page Should Contain Text    History

Director Can Review Administrative Transactions
    [Tags]    director
    Ensure Director Session
    Go To    ${BASE_URL}/admintrans
    Page Header Should Be    Admin Transactions
    Page Should Contain Text    Add a Transaction
    Page Should Contain Text    Reported
    Page Should Contain Text    Historical

Director Can Review Member Administration
    [Tags]    director
    Ensure Director Session
    ${member_id}=    Evaluate JavaScript    ${None}    () => JSON.parse(localStorage.getItem('user')).member.id
    Go To    ${BASE_URL}/members/${member_id}/details
    Page Should Contain Text    Admin Details
    Page Should Contain Text    Edit Member Details
    Page Should Contain Text    Pause / Unpause Membership
    Go To    ${BASE_URL}/members/${member_id}/cards
    Page Should Contain Text    Edit Member Cards
    Go To    ${BASE_URL}/members/${member_id}/lockouts
    Page Should Contain Text    Machine Access
    Go To    ${BASE_URL}/members/${member_id}/training
    Page Should Contain Text    Member Training
    Go To    ${BASE_URL}/members/${member_id}/transactions
    Page Should Contain Text    Member Transactions
    Go To    ${BASE_URL}/members/${member_id}/accounting
    Page Should Contain Text    Membership Accounting
    Go To    ${BASE_URL}/members/${member_id}/history
    Page Should Contain Text    History

Director Can Record A Test Membership Payment
    [Tags]    director    payment
    Ensure Director Session
    Go To    ${BASE_URL}/admintrans
    Click When Ready    css=.transaction-editor .ui.dropdown.search
    Fill Text Safely    css=.transaction-editor .ui.dropdown.search input.search    Robot Member
    Click When Ready    css=.transaction-editor .ui.dropdown.search .menu.visible .item:first-child
    Click When Ready    css=.transaction-editor .ui.dropdown >> nth=1
    Click When Ready    role=option[name="Cash"]
    Click When Ready    css=.transaction-editor .ui.dropdown >> nth=2
    Click When Ready    role=option[name="Membership Dues"]
    Fill Text Safely    input[name="amount"]    1.00
    Fill Text Safely    input[name="number_of_membership_months"]    1
    Fill Text Safely    input[name="memo"]    Robot cash dues test
    Click When Ready    form:has(.transaction-editor) button:text-is("Submit")
    Page Should Contain Text    Added!
    Go To    ${BASE_URL}/members/${ROLE_PAYMENT_MEMBER_ID}/transactions
    Page Should Contain Text    Robot cash dues test

Director Can Change Test Member Notes
    [Tags]    director    admin-change
    Ensure Director Session
    Go To    ${BASE_URL}/members/${ROLE_PAYMENT_MEMBER_ID}/details
    Fill Text Safely    textarea[name="private_notes"]    Updated by Robot director journey.
    Click When Ready    form:has(textarea[name="private_notes"]) button:text-is("Submit")
    Page Should Contain Text    Success!

Director Can Vet The Test Member
    [Tags]    director    admin-change
    Ensure Director Session
    Go To    ${BASE_URL}/vetting
    Page Header Should Be    Vetting
    Click When Ready    button:text-is("Vet Robot Member")
    Click When Ready    button:text-is("You Sure?")
    Wait For Elements State    button:text-is("Vet Robot Member")    hidden
    Go To    ${BASE_URL}/members/${ROLE_PAYMENT_MEMBER_ID}
    Page Should Contain Text    Vetted:

*** Keywords ***
Open Instructor Portal
    ${role_info}=    Ensure Role Accounts
    Set Suite Variable    ${ROLE_COURSE_ID}    ${role_info}[course_id]
    Set Suite Variable    ${ROLE_SESSION_ID}    ${role_info}[session_id]
    Set Suite Variable    ${ROLE_PAYMENT_MEMBER_ID}    ${role_info}[payment_member_id]
    Open Spaceport Browser
    Log In To Spaceport    ${INSTRUCTOR_USERNAME}    ${ROLE_TEST_PASSWORD}

Switch To Payment Member
    Click When Ready    css=.right.menu .item:has(i.sign.out.icon)
    Click When Ready    css=.right.menu .item:has(i.sign.out.icon)
    Wait For Elements State    text=Log In to Spaceport    visible
    Log In To Spaceport    ${PAYMENT_MEMBER_USERNAME}    ${ROLE_TEST_PASSWORD}

Ensure Director Session
    ${current_username}=    Evaluate JavaScript    ${None}    () => JSON.parse(localStorage.getItem('user') || 'null')?.username || ''
    IF    $current_username != $DIRECTOR_USERNAME
        Switch To Director
    END

Switch To Director
    Click When Ready    css=.right.menu .item:has(i.sign.out.icon)
    Click When Ready    css=.right.menu .item:has(i.sign.out.icon)
    Wait For Elements State    text=Log In to Spaceport    visible
    Log In To Spaceport    ${DIRECTOR_USERNAME}    ${ROLE_TEST_PASSWORD}

Log In To Spaceport
    [Arguments]    ${username}    ${password}
    Go To Home Page
    Fill Text Safely    input[name="username"]    ${username}
    Fill Text Safely    input[name="password"]    ${password}
    Click When Ready    button:text-is("Log In")
    Wait For Elements State    text=Latest Training    visible
    Wait For Elements State    text=Latest Transactions    visible
