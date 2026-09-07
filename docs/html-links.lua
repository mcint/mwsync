-- Adjust source-relative URLs for output one directory deeper in docs/html/.
local function output_target(target, rendered_markdown)
  if target == "" or target:match("^[#/?]") or
      target:match("^[%a][%w+%.%-]*:") then
    return target
  end
  local path, suffix = target:match("^([^?#]*)(.*)$")
  path = path:gsub("^%./", "")
  if rendered_markdown and path:match("^[^/]+%.md$") then
    return path:gsub("%.md$", ".html") .. suffix
  end
  return "../" .. target
end

-- Sibling Markdown guides have rendered copies; other links lead to sources.
function Link(link)
  link.target = output_target(link.target, true)
  return link
end

-- Images keep their source names and are resolved relative to docs/.
function Image(image)
  image.src = output_target(image.src, false)
  return image
end
