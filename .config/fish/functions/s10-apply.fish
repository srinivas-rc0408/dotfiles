function s10-apply --description "Link, check, reload; with a message also commit and push"
    # Through bash, so it works even when the script has lost its run permission. It then repairs all the others.
    bash ~/Linux-Customizations/.local/bin/s10-apply $argv
end
