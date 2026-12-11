*** Settings ***
Resource    ../pages/LandingPage.resource
Resource    ../pages/PublicMessagingPage.resource
Resource    ../resources/Common.resource
Suite Setup    Open Spaceport Browser
Suite Teardown    Close Spaceport Browser
Test Tags    smoke    public    stable
Test Teardown    Run Keyword If Test Failed    Capture Debug Artifact    ${TEST NAME}

*** Test Cases ***
Public Landing Page Renders Core Sections
    Go To Home Page
    Landing Page Should Be Visible
    Quick Links Should Be Visible
    Public Stats Should Be Visible
    Unauthorized Operational Statuses Should Be Visible
    Footer And Support Links Should Be Visible
    Gallery Requires Login Message Should Be Visible

Public Messaging Areas Render
    Go To Home Page
    Landing Page Should Be Visible
    Public Messaging Inputs Should Be Visible

Forgot Password Link Navigates
    Go To Home Page
    Landing Page Should Be Visible
    Forgot Password Link Should Navigate

Password Reset Form Accepts An Email Address
    Go To Home Page
    Click When Ready    text=Forgot Password
    Page Should Contain Text    Enter your email and we will send you a password reset link.
    Fill Text Safely    input[name="email"]    member@example.invalid

Login Rejects An Email Address As A Username
    Go To Home Page
    Fill Text Safely    input[name="username"]    member@example.invalid
    Fill Text Safely    input[name="password"]    irrelevant-password
    Click When Ready    button:text-is("Log In")
    Page Should Contain Text    Username, not email.

Guide Link Navigates
    Go To Home Page
    Landing Page Should Be Visible
    Guide Link Should Navigate

Upcoming Classes Feed Renders
    Go To    ${BASE_URL}/classfeed
    Page Should Contain Text    Upcoming Protospace Classes

Class Directory Can Be Searched And Sorted
    Go To    ${BASE_URL}/classes
    Page Should Contain Text    Class List
    Click When Ready    text=Sort by date
    Fill Text Safely    input[aria-label="search products"]    robot-test-no-results
    Click When Ready    text=Clear
    Click When Ready    text=No Filter

Protected Account Page Links Back To Login
    Go To    ${BASE_URL}/account
    Page Should Contain Text    You must login before you can do that!
    Click When Ready    text=login page
    Wait For Url Contains    next=
    Page Should Contain Text    Log In to Spaceport
    Page Should Contain Text    Forgot Password

Protected Cards Page Requires Login
    Go To    ${BASE_URL}/cards
    Page Should Contain Text    You must login before you can do that!
    Page Should Contain Text    Visit our login page, then try again.
